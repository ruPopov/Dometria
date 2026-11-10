"""Discord: знакът от линка на бота и ролята по плана."""
import time

import pytest

from core import auth, discord


@pytest.fixture
def база(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "accounts.sqlite")
    monkeypatch.setenv("DISCORD_LINK_SECRET", "proba-tayna")
    auth._fails.clear()
    return tmp_path / "accounts.sqlite"


@pytest.fixture
def бот(monkeypatch):
    заявки = []

    def _bot(път, тяло):
        заявки.append((път, тяло))
        if път == "/whois":
            return {"name": "Ана", "username": "ana", "avatar": "https://cdn/a.png", "guild": "9", "current": None}
        return {"role": тяло["plan"].capitalize(), "name": "ana", "guild": "9"}

    monkeypatch.setattr(discord, "_bot", _bot)
    return заявки


def знак(discord_id="123456789012345678", след=900):
    return discord.sign(discord_id, int(time.time()) + след)


def test_знакът_се_проверява(база):
    assert discord.check(знак()) == "123456789012345678"
    добър = знак()
    подправен = добър.replace("123456789012345678", "999999999999999999")
    # последният знак — сменен с друг; „0“ на място, където вече е „0“,
    # оставяше подписа верен (подписът зависи от часа — понякога се случваше)
    друг_край = добър[:-1] + ("1" if добър.endswith("0") else "0")
    for лош in (None, "", "abc", подправен, друг_край, знак(след=-10)):
        with pytest.raises(discord.DiscordError):
            discord.check(лош)


def test_прегледът_показва_кой_discord_се_свързва(база, бот):
    t = знак("555")
    преглед = discord.preview(t)
    assert преглед["id"] == "555" and преглед["username"] == "ana" and преглед["expires"] == int(t.split(".")[1])
    assert бот == [("/whois", {"discord_id": "555"})]
    with pytest.raises(discord.DiscordError):
        discord.preview(знак("555", след=-1))


def test_изтекъл_промо_план_и_неплатена_вноска_са_free(база, бот):
    from core import billing

    auth.register("ana@primer.bg", "dulga-parola-1")
    auth.set_plan(1, "pro", until=time.time() + 3600)       # промо: Про за час
    discord.verify(1, знак("111"))
    assert discord.links() == {"111": "pro"}
    auth.set_plan(1, "pro", until=time.time() - 1)          # промото изтече
    assert discord.links() == {"111": "free"}
    auth.set_plan(1, "max")                                  # платен Макс, после отказана карта
    with billing._db() as con:
        con.execute("INSERT INTO billing(user_id, plan, status, updated_at) VALUES(1, 'max', 'past_due', 0)")
    assert discord.links() == {"111": "free"} and auth.usage(1)["plan"] == "max"   # сайтът пази плана
    assert discord.verify(1, знак("111"))["plan"] == "free"
    with billing._db() as con:
        con.execute("UPDATE billing SET status = 'active' WHERE user_id = 1")
    assert discord.links() == {"111": "max"}


def test_управлението_от_discord(база, бот):
    auth.register("ana@primer.bg", "dulga-parola-1", "Ана")
    assert discord._cli(["info", "777"]) == {"error": "Този човек няма вързан профил в Dometria — нека натисне „Verify“."}
    discord.verify(1, знак("777"))
    инфо = discord._cli(["info", "777"])
    assert инфо["email"] == "ana@primer.bg" and инфо["plan"] == "free" and инфо["subscription"] is None
    след = discord._cli(["plan", "777", "max", str(30 * 86400), "42"])       # Макс за 30 дни
    assert след["plan"] == "max" and abs(след["until"] - (time.time() + 30 * 86400)) < 5
    assert discord.links() == {"777": "max"}
    assert discord._cli(["plan", "777", "pro", "0", "42"])["until"] is None    # без край
    assert discord._cli(["plan", "777", "gold", "0", "42"]) == {"error": "няма такъв план: gold"}
    with discord._db() as con:
        assert [r["plan"] for r in con.execute("SELECT plan FROM admin_grants ORDER BY id")] == ["max", "pro"]
    дадени = discord._cli(["gens", "777", "give", "10", "42"])
    assert дадени["change"] == 10 and дадени["bonus"] == 10
    assert discord._cli(["gens", "777", "take", "4", "42"])["bonus"] == 6
    with discord._db() as con:
        assert [r[0] for r in con.execute("SELECT change FROM admin_generations ORDER BY id")] == [10, -4]
    assert discord._cli(["unlink", "777"])["unlinked"] and discord.links() == {}
    assert "error" in discord._cli(["what"])


def test_ролята_е_по_плана_и_един_discord_на_профил(база, бот):
    auth.register("ana@primer.bg", "dulga-parola-1")
    assert discord.verify(1, знак("111"))["role"] == "Free"      # и безплатният профил влиза
    auth.set_plan(1, "pro")
    assert discord.verify(1, знак("111"))["role"] == "Pro"
    auth.set_plan(1, "max")
    assert discord.verify(1, знак("222"))["role"] == "Max"
    assert бот[-1] == ("/link", {"discord_id": "222", "plan": "max", "drop": ["111"]})
    assert discord.links() == {"222": "max"}
    auth.set_plan(1, "free")                      # спрян абонамент → сверката на бота слага Free
    assert discord.links() == {"222": "free"}
