"""Промо кодовете (var/promo.json) — от командния ред.

    .venv/bin/python -m tools.promo list
    .venv/bin/python -m tools.promo add ARCHI100 --plans pro max --uses 20 --expires 2026-12-31 --note "за приятели"
    .venv/bin/python -m tools.promo add PRO3 --plans pro --months 3 --uses 5
    .venv/bin/python -m tools.promo remove ARCHI100
"""
import argparse

from core import promo


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Промо кодове на ArchiStudio")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    add = sub.add_parser("add")
    add.add_argument("code")
    add.add_argument("--percent", type=int, default=100)
    add.add_argument("--plans", nargs="*", default=[])
    add.add_argument("--months", type=int, default=None)
    add.add_argument("--uses", type=int, default=None)
    add.add_argument("--expires", default=None, help="ГГГГ-ММ-ДД")
    add.add_argument("--note", default="")
    rm = sub.add_parser("remove")
    rm.add_argument("code")
    args = parser.parse_args(argv)

    codes = promo.load()
    if args.cmd == "list":
        with promo._db() as con:
            for c in codes:
                used = con.execute("SELECT COUNT(*) FROM promo_redemptions WHERE code = ?", (c["code"],)).fetchone()[0]
                print(f"{c['code']:<14} {c.get('percent', 100):>3} %  планове: {','.join(c.get('plans') or ['всички'])}"
                      f"  месеци: {c.get('months') or 'периода'}  ползван: {used}/{c.get('max_uses') or '∞'}"
                      f"  до: {c.get('expires') or '—'}  {c.get('note', '')}")
        return 0
    if args.cmd == "add":
        code = args.code.strip().upper()
        codes = [c for c in codes if c["code"].upper() != code]
        codes.append({"code": code, "percent": args.percent, "plans": args.plans, "months": args.months,
                      "max_uses": args.uses, "expires": args.expires, "note": args.note})
        promo.save(codes)
        print(f"добавен {code}")
        return 0
    codes = [c for c in codes if c["code"].upper() != args.code.strip().upper()]
    promo.save(codes)
    print(f"махнат {args.code}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
