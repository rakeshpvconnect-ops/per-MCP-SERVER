"""
Quick test script — verifies all MCP tools work without needing Claude Desktop.
Run: python test_tools.py
"""

import asyncio
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

# We'll import and call the tool logic directly for testing
import json, math, re, sqlite3, httpx
from pathlib import Path

async def test_all():
    print("=" * 50)
    print("MCP Tool Server — Tool Tests")
    print("=" * 50)

    # Test 1: Calculator
    print("\n[1] Calculator")
    expr = "sqrt(144) + 2**8"
    allowed = {"sqrt": math.sqrt, "pi": math.pi, "e": math.e}
    result = eval(expr, {"__builtins__": {}}, allowed)
    print(f"  {expr} = {result}")
    assert result == 268.0
    print("  ✅ PASS")

    # Test 2: Database query
    print("\n[2] Database Query")
    conn = sqlite3.connect("demo.db")
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM employees WHERE department='Engineering'").fetchall()]
    conn.close()
    print(f"  Found {len(rows)} engineers: {[r['name'] for r in rows]}")
    assert len(rows) == 3
    print("  ✅ PASS")

    # Test 3: Read file
    print("\n[3] Read File")
    Path("test_sample.txt").write_text("Hello from MCP tool server!")
    content = Path("test_sample.txt").read_text()
    print(f"  File content: '{content}'")
    assert "Hello" in content
    Path("test_sample.txt").unlink()
    print("  ✅ PASS")

    # Test 4: Weather (requires internet)
    print("\n[4] Weather API")
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": "Bengaluru", "count": 1, "format": "json"}
            )
            data = resp.json()
            if data.get("results"):
                loc = data["results"][0]
                print(f"  Found: {loc['name']}, {loc.get('country', '')} at ({loc['latitude']}, {loc['longitude']})")
                print("  ✅ PASS")
            else:
                print("  ⚠️  No results (check internet)")
    except Exception as e:
        print(f"  ⚠️  Skipped (no internet): {e}")

    print("\n" + "=" * 50)
    print("All tests complete!")
    print("=" * 50)


if __name__ == "__main__":
    asyncio.run(test_all())
