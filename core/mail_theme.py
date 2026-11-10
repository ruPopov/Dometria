"""Темите на писмата от пощата (core/webmail.py) — как изглежда писмото у получателя.

    dometria   индигова шапка с логото, бял лист, подпис със знака, долна част с връзки
    light      бяло писмо, малко лого и тънка индигова линия, кратка долна част
    plain      само текстът (подписът е в него, като в обикновено писмо)

Имейл програмите не са браузъри: Outlook не разбира CSS оформление, Gmail реже
част от <style>. Затова всичко е таблици със стиловете в самите тагове; <style>
горе е само за телефона (по-тесни полета) и за програмите, които го четат.
Логата и иконките на профилите (сайт, Discord, Instagram, TikTok, YouTube) са
PNG на сайта (/assets/email/) — SVG не се показва в Gmail.
Текстът над всичко (preheader) е скрит: той е редът, който програмата показва
под темата в списъка — иначе там излиза „dometria.app“ от шапката.
"""
from __future__ import annotations

import html as htmlmod
import re

THEMES = {"dometria": "Dometria", "light": "Светла", "plain": "Без тема"}
DEFAULT = "dometria"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
INK, MUTED, ACCENT, LINE = "#1b2114", "#6c705f", "#274aff", "#ece9e4"


def _inline(body: str) -> str:
    """Стиловете в самите тагове — за програмите, които махат <style>."""
    правила = {
        "a": f"color:{ACCENT};text-decoration:underline",
        "p": "margin:0 0 14px",
        "blockquote": f"margin:14px 0;padding:2px 0 2px 14px;border-left:3px solid #dcd7cc;color:#535949",
        "ul": "margin:0 0 14px;padding-left:22px", "ol": "margin:0 0 14px;padding-left:22px",
        "li": "margin:0 0 4px", "h1": f"margin:0 0 14px;font-size:24px;line-height:1.25;letter-spacing:-.01em;color:{INK}", "h2": f"margin:0 0 10px;font-size:18px;color:{INK}",
        "img": "max-width:100%;height:auto;border:0",
    }

    def таг(m: re.Match) -> str:
        име, атрибути = m.group(1), m.group(2) or ""
        стил = правила[име.lower()]
        if re.search(r'\sstyle="', атрибути):
            атрибути = re.sub(r'\sstyle="', f' style="{стил};', атрибути, count=1)
        else:
            атрибути = f' style="{стил}"' + атрибути
        return f"<{име}{атрибути}>"
    return re.sub(r"<(a|p|blockquote|ul|ol|li|h1|h2|img)(\s[^>]*)?>", таг, body, flags=re.I)


def _preheader(text: str) -> str:
    text = htmlmod.escape(re.sub(r"\s+", " ", text).strip()[:140])
    # невидимите знаци след текста не пускат долната част на писмото в прегледа
    return (f'<div style="display:none;max-height:0;max-width:0;overflow:hidden;opacity:0;mso-hide:all;font-size:1px;line-height:1px;color:#ffffff">'
            f'{text}{"&#847;&zwnj;&nbsp;" * 60}</div>')


TAGLINE = {"bg": "от чертеж до обзаведен 3D апартамент", "en": "from floor plan to a furnished 3D home"}


def _document(subject: str, inner: str, background: str, lang: str = "bg") -> str:
    return f"""<!doctype html>
<html lang="{lang}" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="color-scheme" content="light only">
<meta name="supported-color-schemes" content="light">
<title>{htmlmod.escape(subject)}</title>
<style>
  a{{color:{ACCENT}}}
  blockquote{{margin:14px 0;padding:2px 0 2px 14px;border-left:3px solid #dcd7cc;color:#535949}}
  @media (max-width:620px){{
    .px{{padding-left:22px !important;padding-right:22px !important}}
    .card{{border-radius:0 !important}}
    .outer{{padding:0 !important}}
  }}
</style>
</head>
<body style="margin:0;padding:0;background:{background};-webkit-text-size-adjust:100%">
{inner}
</body>
</html>"""


def _social_row(social, site: str, size: int) -> str:
    """Иконките на профилите — в индигови кръгчета; без снимки се чете името им."""
    клетки = "".join(
        f'<td style="padding:0 {8 if size > 26 else 6}px 0 0"><a href="{htmlmod.escape(url)}" title="{htmlmod.escape(име)}" style="text-decoration:none">'
        f'<img src="{site}/assets/email/ic-{ключ}.png" width="{size}" height="{size}" alt="{htmlmod.escape(име)}" '
        f'style="display:block;border:0;width:{size}px;height:{size}px;font:600 11px/{size}px {FONT};color:{ACCENT}"></a></td>'
        for ключ, име, url in social if url)
    return f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>{клетки}</tr></table>' if клетки else ""


def _signature_block(*, name: str, signature: str, address: str, site: str, mark: bool) -> str:
    знак = (f'<td valign="top" style="padding:2px 14px 0 0"><img src="{site}/assets/email/mark.png" width="40" height="40" alt="" '
            f'style="display:block;border:0;width:40px;height:40px"></td>') if mark else ""
    # абзаците в подписа — без отстъпа на тялото, иначе адресът отива далеч
    подпис = f'<div style="margin-top:2px">{_inline(signature).replace("margin:0 0 14px", "margin:0")}</div>' if signature.strip() else ""
    return f"""<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>{знак}
<td valign="top" style="font:14px/1.5 {FONT};color:#535949">
<div style="font-weight:700;color:{INK}">{htmlmod.escape(name)}</div>{подпис}
<div style="margin-top:2px"><a href="mailto:{address}" style="color:{ACCENT};text-decoration:none">{address}</a></div>
</td></tr></table>"""


def _dometria(body, *, subject, name, signature, address, site, social, preview, lang):
    подпис = _signature_block(name=name, signature=signature, address=address, site=site, mark=True)
    inner = f"""{_preheader(preview)}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#f2f0ec" style="background:#f2f0ec">
<tr><td class="outer" align="center" style="padding:32px 12px 40px">
<table role="presentation" class="card" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;border-radius:20px;overflow:hidden;box-shadow:0 18px 40px -24px rgba(27,33,20,.45)">
<tr><td class="px" bgcolor="{ACCENT}" style="background:{ACCENT};background-image:linear-gradient(120deg,#1e38e9 0%,#3b67fe 55%,#648efe 100%);padding:24px 36px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
<td valign="middle"><a href="{site}" style="text-decoration:none"><img src="{site}/assets/email/logo-on-indigo.png" width="168" height="30" alt="Dometria"
 style="display:block;border:0;width:168px;height:30px;color:#ffffff;font:700 22px/30px {FONT}"></a></td>
<td valign="middle" align="right" style="font:600 12px/1 {FONT};letter-spacing:.06em;color:#e8e3d8">{htmlmod.escape(site.split('://')[-1])}</td>
</tr></table>
</td></tr>
<tr><td class="px" bgcolor="#ffffff" style="background:#ffffff;padding:34px 36px 10px;font:15px/1.65 {FONT};color:{INK}">
{_inline(body)}
</td></tr>
<tr><td class="px" bgcolor="#ffffff" style="background:#ffffff;padding:10px 36px 32px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr><td style="border-top:1px solid {LINE};padding-top:20px">
{подпис}
</td></tr></table>
</td></tr>
<tr><td class="px" bgcolor="#fbfaf8" style="background:#fbfaf8;border-top:1px solid {LINE};padding:22px 36px 24px;font:12px/1.65 {FONT};color:#91907b">
{_social_row(social, site, 30)}
<div style="margin-top:14px"><b style="color:{ACCENT}">Dometria</b> — {TAGLINE.get(lang, TAGLINE["bg"])}</div>
<div><a href="{site}" style="color:{ACCENT};text-decoration:none">{htmlmod.escape(site.split('://')[-1])}</a>
 &nbsp;·&nbsp; <a href="mailto:{address}" style="color:{ACCENT};text-decoration:none">{address}</a></div>
</td></tr>
</table>
</td></tr>
</table>"""
    return _document(subject, inner, "#f2f0ec", lang)


def _light(body, *, subject, name, signature, address, site, social, preview, lang):
    подпис = _signature_block(name=name, signature=signature, address=address, site=site, mark=False)
    inner = f"""{_preheader(preview)}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#ffffff" style="background:#ffffff">
<tr><td class="outer" align="center" style="padding:28px 12px 36px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px">
<tr><td style="height:3px;line-height:3px;font-size:0;background:{ACCENT};border-radius:3px">&nbsp;</td></tr>
<tr><td class="px" style="padding:22px 8px 6px"><a href="{site}" style="text-decoration:none"><img src="{site}/assets/email/logo.png" width="135" height="24" alt="Dometria"
 style="display:block;border:0;width:135px;height:24px;color:{INK};font:700 18px/24px {FONT}"></a></td></tr>
<tr><td class="px" style="padding:20px 8px 8px;font:15px/1.65 {FONT};color:{INK}">
{_inline(body)}
</td></tr>
<tr><td class="px" style="padding:8px 8px 22px">{подпис}</td></tr>
<tr><td class="px" style="border-top:1px solid {LINE};padding:16px 8px 0;font:12px/1.6 {FONT};color:#91907b">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
<td valign="middle" style="font:12px/1.6 {FONT};color:#91907b">Dometria · <a href="{site}" style="color:#91907b">{htmlmod.escape(site.split('://')[-1])}</a></td>
<td valign="middle" align="right">{_social_row(social, site, 24)}</td>
</tr></table>
</td></tr>
</table>
</td></tr>
</table>"""
    return _document(subject, inner, "#ffffff", lang)


def _plain(body, *, subject, name, signature, address, site, social, preview, lang):
    return (f'<div style="font:14px/1.6 {FONT};color:{INK}">{_inline(body)}</div>')


_RENDER = {"dometria": _dometria, "light": _light, "plain": _plain}


def render(theme: str, body: str, *, subject: str, name: str, signature: str, address: str, site: str,
           social: list[tuple[str, str, str]] = (), preview: str = "", lang: str = "bg") -> str:
    """Писмото за получателя: тялото (вече изчистено) в рамката на темата.
    social — (ключ, име, адрес): site, discord, instagram, tiktok, youtube."""
    return _RENDER.get(theme, _RENDER[DEFAULT])(body, subject=subject, name=name, signature=signature,
                                                 address=address, site=site.rstrip("/"), social=list(social),
                                                 preview=preview, lang=lang)
