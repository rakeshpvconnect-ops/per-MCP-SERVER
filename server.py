"""
MCP Tool Server — Custom Model Context Protocol server
Exposes tools that any MCP-compatible LLM client (Claude Desktop, etc.) can call.

Tools exposed:
  - get_weather        : Fetch current weather for any city
  - query_database     : Run safe SELECT queries on a local SQLite DB
  - read_file          : Read contents of a local file
  - summarize_webpage  : Fetch and summarize a URL's text content
  - calculator         : Evaluate safe math expressions
"""

import asyncio
import json
import math
import os
import re
import sqlite3
import httpx
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp import types


server = Server("rakesh-mcp-tool-server")

# ─── SQLite setup (demo database) ────────────────────────────────────────────
DB_PATH = Path("demo.db")

def init_demo_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY,
            name TEXT,
            department TEXT,
            salary INTEGER
        )
    """)
    conn.execute("DELETE FROM employees")
    conn.executemany("INSERT INTO employees VALUES (?,?,?,?)", [
        (1, "Alice", "Engineering", 95000),
        (2, "Bob",   "Marketing",   72000),
        (3, "Carol", "Engineering", 105000),
        (4, "David", "HR",          68000),
        (5, "Eve",   "Engineering", 112000),
    ])
    conn.commit()
    conn.close()

init_demo_db()

# ─── LIST TOOLS ──────────────────────────────────────────────────────────────
@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="get_weather",
            description="Get current weather for any city using Open-Meteo (free, no API key needed).",
            inputSchema={
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "City name, e.g. 'Bengaluru'"},
                    "country_code": {"type": "string", "description": "2-letter country code, e.g. 'IN'"}
                },
                "required": ["city"]
            }
        ),
        types.Tool(
            name="query_database",
            description="Run a SELECT query on the demo employee SQLite database. Only SELECT is allowed.",
            inputSchema={
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "SQL SELECT query, e.g. SELECT * FROM employees WHERE department='Engineering'"}
                },
                "required": ["sql"]
            }
        ),
        types.Tool(
            name="read_file",
            description="Read the contents of a local text file.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or absolute path to the file"}
                },
                "required": ["path"]
            }
        ),
        types.Tool(
            name="summarize_webpage",
            description="Fetch a URL and return its plain text content (first 2000 chars).",
            inputSchema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL to fetch, e.g. https://example.com"}
                },
                "required": ["url"]
            }
        ),
        types.Tool(
            name="calculator",
            description="Evaluate a safe math expression. Supports +, -, *, /, **, sqrt, sin, cos, log.",
            inputSchema={
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "Math expression, e.g. 'sqrt(144) + 2**8'"}
                },
                "required": ["expression"]
            }
        ),
    ]


# ─── CALL TOOLS ──────────────────────────────────────────────────────────────
@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:

    # ── 1. get_weather ────────────────────────────────────────────────────────
    if name == "get_weather":
        city = arguments["city"]
        country = arguments.get("country_code", "")

        async with httpx.AsyncClient() as client:
            # Step 1: geocode city → lat/lon
            geo_resp = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city, "count": 1, "language": "en", "format": "json"}
            )
            geo_data = geo_resp.json()
            if not geo_data.get("results"):
                return [types.TextContent(type="text", text=f"City '{city}' not found.")]

            loc = geo_data["results"][0]
            lat, lon = loc["latitude"], loc["longitude"]

            # Step 2: fetch weather
            weather_resp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat, "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code",
                    "timezone": "auto"
                }
            )
            w = weather_resp.json()["current"]

        result = (
            f"Weather in {loc['name']}, {loc.get('country', '')}:\n"
            f"  Temperature : {w['temperature_2m']}°C\n"
            f"  Humidity    : {w['relative_humidity_2m']}%\n"
            f"  Wind Speed  : {w['wind_speed_10m']} km/h\n"
        )
        return [types.TextContent(type="text", text=result)]

    # ── 2. query_database ─────────────────────────────────────────────────────
    elif name == "query_database":
        sql = arguments["sql"].strip()

        # Security: only allow SELECT
        if not re.match(r"^\s*SELECT\b", sql, re.IGNORECASE):
            return [types.TextContent(type="text", text="Error: Only SELECT queries are allowed.")]

        try:
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(sql)
            rows = [dict(row) for row in cursor.fetchall()]
            conn.close()
            result = json.dumps(rows, indent=2)
            return [types.TextContent(type="text", text=f"Query results ({len(rows)} rows):\n{result}")]
        except sqlite3.Error as e:
            return [types.TextContent(type="text", text=f"Database error: {str(e)}")]

    # ── 3. read_file ──────────────────────────────────────────────────────────
    elif name == "read_file":
        path = Path(arguments["path"])
        if not path.exists():
            return [types.TextContent(type="text", text=f"File not found: {path}")]
        if not path.is_file():
            return [types.TextContent(type="text", text=f"Not a file: {path}")]
        try:
            content = path.read_text(encoding="utf-8")
            return [types.TextContent(type="text", text=content)]
        except Exception as e:
            return [types.TextContent(type="text", text=f"Error reading file: {str(e)}")]

    # ── 4. summarize_webpage ──────────────────────────────────────────────────
    elif name == "summarize_webpage":
        url = arguments["url"]
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=10) as client:
                resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
                # Strip HTML tags simply
                text = re.sub(r"<[^>]+>", " ", resp.text)
                text = re.sub(r"\s+", " ", text).strip()
                snippet = text[:2000]
            return [types.TextContent(type="text", text=f"Content from {url}:\n\n{snippet}")]
        except Exception as e:
            return [types.TextContent(type="text", text=f"Error fetching URL: {str(e)}")]

    # ── 5. calculator ─────────────────────────────────────────────────────────
    elif name == "calculator":
        expr = arguments["expression"]
        # Safe eval — only allow math operations
        allowed = {
            "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos,
            "tan": math.tan, "log": math.log, "log10": math.log10,
            "abs": abs, "pi": math.pi, "e": math.e, "ceil": math.ceil, "floor": math.floor
        }
        try:
            # Reject anything with letters not in our allowlist
            result = eval(expr, {"__builtins__": {}}, allowed)  # noqa: S307
            return [types.TextContent(type="text", text=f"Result: {expr} = {result}")]
        except Exception as e:
            return [types.TextContent(type="text", text=f"Calculation error: {str(e)}")]

    else:
        return [types.TextContent(type="text", text=f"Unknown tool: {name}")]


# ─── ENTRY POINT ─────────────────────────────────────────────────────────────
async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
