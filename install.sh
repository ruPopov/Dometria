#!/usr/bin/env bash
# Dometria — инсталация с една команда.
#
#   ./install.sh            missing_any tool за сайта и строежа: Python среда, пакети, Blender,
#                           gltfpack и моделите за дълбочина (скенера)
#   ./install.sh --browser  и Chromium за вноса на продукти по адрес и браузърните тестове
#   ./install.sh --check    само check: какво е налично и какво missing
#
# Скриптът може да се пуска многократно — свалено веднъж не се сваля пак.
# Пускане след това:  .venv/bin/python server.py   (сайтът е на http://127.0.0.1:8000)
set -euo pipefail
cd "$(dirname "$0")"

BLENDER_VERSION="5.2.2"
BLENDER_URL="https://download.blender.org/release/Blender5.2/blender-${BLENDER_VERSION}-linux-x64.tar.xz"
GLTFPACK_URL="https://github.com/zeux/meshoptimizer/releases/download/v1.3/gltfpack-ubuntu.zip"
PYTHON_MIN="3.12"

GREEN=$'\e[32m'; RED=$'\e[31m'; YELLOW=$'\e[33m'; RESET=$'\e[0m'
step() { printf '\n%s▸ %s%s\n' "$YELLOW" "$1" "$RESET"; }
ok() { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$1"; }
missing() { printf '  %s✗%s %s\n' "$RED" "$RESET" "$1"; }
die() { printf '\n%sГрешка:%s %s\n' "$RED" "$RESET" "$1" >&2; exit 1; }

WITH_BROWSER=0; CHECK_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --browser) WITH_BROWSER=1 ;;
        --check) CHECK_ONLY=1 ;;
        -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) die "непознат параметър: $arg (виж ./install.sh --help)" ;;
    esac
done

[ "$(uname -s)" = "Linux" ] || die "скриптът е за Linux (x86-64). На друга система ползвай Docker: docker compose up --build"
[ "$(uname -m)" = "x86_64" ] || die "Blender и gltfpack се свалят за x86-64; на $(uname -m) ползвай Docker"

# --- Python ---------------------------------------------------------------------------
find_python() {
    for candidate in python3.14 python3.13 python3.12 python3; do
        if command -v "$candidate" >/dev/null 2>&1 &&
           "$candidate" -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" 2>/dev/null; then
            command -v "$candidate"; return 0
        fi
    done
    return 1
}

check() {
    local missing_any=0
    step "Проверка"
    if [ -x .venv/bin/python ]; then ok "Python среда: $(.venv/bin/python --version)"; else missing "Python среда (.venv)"; missing_any=1; fi
    if [ -x .venv/bin/python ] && .venv/bin/python -c "import shapely, trimesh, pydantic, numpy, scipy, skimage, onnxruntime, nh3, PIL" 2>/dev/null; then
        ok "Python пакети"; else missing "Python пакети (requirements.txt)"; missing_any=1; fi
    if [ -x vendor/blender/blender ]; then ok "Blender: $(vendor/blender/blender --version 2>/dev/null | head -1)"; else missing "Blender (vendor/blender)"; missing_any=1; fi
    if [ -x vendor/gltfpack ]; then ok "gltfpack: $(vendor/gltfpack -v 2>&1 | head -1)"; else missing "gltfpack (vendor/gltfpack)"; missing_any=1; fi
    if [ -s vendor/depth/da2-small.onnx ] && [ -s vendor/depth/da3-small/model.onnx_data ]; then
        ok "модели за дълбочина (скенерът)"; else missing "модели за дълбочина (vendor/depth)"; missing_any=1; fi
    if [ -f .env ]; then
        if grep -q '^GEMINI_API_KEY=..' .env; then ok ".env с ключ за Gemini"
        else printf '  %s!%s .env е без GEMINI_API_KEY — сайтът и демото работят, разчитането на чертежи не\n' "$YELLOW" "$RESET"; fi
    else missing ".env (копирай .env.example)"; missing_any=1; fi
    if [ -x .venv/bin/python ] && .venv/bin/python -c "import playwright" 2>/dev/null &&
       ls ~/.cache/ms-playwright/chromium-* >/dev/null 2>&1; then
        ok "Chromium (по желание)"; else printf '  %s·%s Chromium не е инсталиран (по желание: ./install.sh --browser)\n' "$YELLOW" "$RESET"; fi
    return $missing_any
}

if [ $CHECK_ONLY = 1 ]; then
    check && printf '\n%sВсичко е налично.%s Пускане: .venv/bin/python server.py\n' "$GREEN" "$RESET" && exit 0
    exit 1
fi

for tool in curl tar unzip; do
    command -v "$tool" >/dev/null 2>&1 || die "липсва „$tool“ (Debian/Ubuntu: sudo apt install $tool)"
done

step "Python среда"
if [ ! -x .venv/bin/python ]; then
    PYTHON="$(find_python)" || die "трябва Python $PYTHON_MIN или по-нов (Ubuntu: sudo apt install python3.12 python3.12-venv)"
    "$PYTHON" -m venv .venv || die "venv не се създаде (Ubuntu: sudo apt install python3-venv)"
fi
ok "$(.venv/bin/python --version) в .venv"

step "Python пакети"
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt
ok "пакетите от requirements.txt"

step "Blender $BLENDER_VERSION (строи мебелите и декора)"
if [ -x vendor/blender/blender ]; then
    ok "вече е свален"
else
    mkdir -p vendor
    tmp="$(mktemp -d)"
    curl -fL --progress-bar -o "$tmp/blender.tar.xz" "$BLENDER_URL"
    tar -xJf "$tmp/blender.tar.xz" -C "$tmp"
    rm -rf vendor/blender
    mv "$tmp"/blender-"$BLENDER_VERSION"-linux-x64 vendor/blender
    rm -rf "$tmp"
    ok "vendor/blender"
fi

step "gltfpack (свива 3D моделите за огледа)"
if [ -x vendor/gltfpack ]; then
    ok "вече е свален"
else
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/gltfpack.zip" "$GLTFPACK_URL"
    unzip -q -o "$tmp/gltfpack.zip" -d "$tmp"
    install -m 755 "$tmp/gltfpack" vendor/gltfpack
    rm -rf "$tmp"
    ok "vendor/gltfpack"
fi

step "Модели за дълбочина (скенерът за дома, ~210 MB)"
.venv/bin/python tools/get_depth_model.py

if [ $WITH_BROWSER = 1 ]; then
    step "Chromium (внос по адрес и браузърни тестове)"
    .venv/bin/python -m playwright install --with-deps chromium 2>/dev/null || .venv/bin/python -m playwright install chromium
    ok "Chromium"
fi

step "Настройки"
if [ -f .env ]; then
    ok ".env вече го има — не се пипа"
else
    cp .env.example .env
    ok ".env е създаден от .env.example — сложи ключ за Gemini, ако ще разчиташ чертежи"
fi

check || true
printf '\n%sГотово.%s Пускане:  .venv/bin/python server.py   →  http://127.0.0.1:8000\n' "$GREEN" "$RESET"
