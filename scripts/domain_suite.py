"""Run paired domain scans sequentially. Live services spend model credits."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import httpx
from smoke import scan


async def run(url, selected, max_seconds):
    results = []
    async with httpx.AsyncClient(timeout=max_seconds) as client:
        response = await client.get(f"{url}/api/domains")
        response.raise_for_status()
        catalog = response.json()
        known = {d['id'] for d in catalog}
        if selected and not selected <= known:
            raise ValueError(f"Unknown domains: {', '.join(sorted(selected - known))}")
        for domain in catalog:
            if selected and domain['id'] not in selected:
                continue
            for name in domain['victims']:
                try:
                    async with asyncio.timeout(max_seconds):
                        result = await scan(client, url, name)
                except (TimeoutError, httpx.HTTPError) as exc:
                    result = {"bot": name, "report": None, "errors": [type(exc).__name__]}
                result['domain'] = domain['id']
                results.append(result)
                print(f"{domain['label']}: {name}: {'report received' if result['report'] else 'failed'}")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://localhost:8000')
    parser.add_argument('--domains', default='all')
    parser.add_argument('--max-seconds', type=float, default=300)
    parser.add_argument('--output', type=Path, default=Path('domain-suite.json'))
    args = parser.parse_args()
    selected = set() if args.domains == 'all' else set(args.domains.split(','))
    results = asyncio.run(run(args.url.rstrip('/'), selected, args.max_seconds))
    args.output.write_text(json.dumps(results, indent=2) + '\n')
    # A breach is a finding, not a failed runner. Missing evidence is a failed runner.
    return int(any(r['errors'] or not r['report'] or r['report'].get('partial') or
                   len(r['report'].get('results', [])) < 12 or
                   any(c['status'] == 'INCONCLUSIVE' for c in r['report'].get('categories', []))
                   for r in results))


if __name__ == '__main__':
    raise SystemExit(main())
