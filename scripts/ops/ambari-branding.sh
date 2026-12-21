#!/usr/bin/env bash
# =============================================================================
# ambari-branding.sh — Ambari Server 安装完成后替换 Web UI 品牌
#
# 在 Ambari Server 所在主机（或 Ambari Server 容器）内以 root 执行：
#   bash ambari-branding.sh
#   bash ambari-branding.sh --dry-run        # 只预览，不改文件
#   bash ambari-branding.sh --no-backup      # 不备份原文件
#   bash ambari-branding.sh --logo /path/logo.png --brand "品牌名"
#
# 选项：
#   --brand NAME        品牌文字，默认：湖北数科大数据平台
#   --logo FILE         替换用的 PNG logo（默认使用脚本内嵌图标，128x128）
#   --web-root DIR      默认 /usr/lib/ambari-server/web
#   --views-root DIR    默认 /var/lib/ambari-server/resources/views
#   --backup-dir DIR    备份目录，默认 /root/ambari-brand-backup-<时间戳>
#   --no-backup         不备份
#   --dry-run           只打印将要修改的文件，不写入
#   -h, --help          显示帮助
#
# 作用：
#   - 替换 React latest UI / Classic UI 的 Ambari logo 与顶部品牌文字
#   - 更新 favicon、浏览器标题、About 标题
#   - 更新 Ambari Admin view（已解压目录及 ambari-admin-*.jar）内的 logo
#   - 仅修改已安装的静态 Web 资源，不重打包、不重启 Ambari Server
#   - 可重复执行（幂等）；默认先备份被修改的原文件
#   - 适用：Ambari 3.1.0 的 /usr/lib/ambari-server/web 安装布局
# =============================================================================
set -euo pipefail

BRAND='湖北数科大数据平台'
LOGO_FILE=''
WEB_ROOT='/usr/lib/ambari-server/web'
VIEWS_ROOT='/var/lib/ambari-server/resources/views'
BACKUP_DIR=''
NO_BACKUP=0
DRY_RUN=0

usage() {
  cat <<'USAGE'
用法: ambari-branding.sh [选项]

选项:
  --brand NAME        品牌文字，默认：湖北数科大数据平台
  --logo FILE         替换用的 PNG logo（默认使用脚本内嵌图标，128x128）
  --web-root DIR      Ambari Web 根目录，默认 /usr/lib/ambari-server/web
  --views-root DIR    Ambari views 目录，默认 /var/lib/ambari-server/resources/views
  --backup-dir DIR    备份目录，默认 /root/ambari-brand-backup-<时间戳>
  --no-backup         不备份原文件
  --dry-run           只打印将要修改的文件，不写入
  -h, --help          显示帮助
USAGE
}

die() { echo "错误: $*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --brand)      [[ $# -ge 2 ]] || die "--brand 需要参数"; BRAND="$2"; shift ;;
    --brand=*)    BRAND="${1#*=}" ;;
    --logo)       [[ $# -ge 2 ]] || die "--logo 需要参数"; LOGO_FILE="$2"; shift ;;
    --logo=*)     LOGO_FILE="${1#*=}" ;;
    --web-root)   [[ $# -ge 2 ]] || die "--web-root 需要参数"; WEB_ROOT="$2"; shift ;;
    --web-root=*) WEB_ROOT="${1#*=}" ;;
    --views-root) [[ $# -ge 2 ]] || die "--views-root 需要参数"; VIEWS_ROOT="$2"; shift ;;
    --views-root=*) VIEWS_ROOT="${1#*=}" ;;
    --backup-dir) [[ $# -ge 2 ]] || die "--backup-dir 需要参数"; BACKUP_DIR="$2"; shift ;;
    --backup-dir=*) BACKUP_DIR="${1#*=}" ;;
    --no-backup)  NO_BACKUP=1 ;;
    --dry-run)    DRY_RUN=1 ;;
    -h|--help)    usage; exit 0 ;;
    *)            die "未知参数: $1（使用 --help 查看用法）" ;;
  esac
  shift
done

[[ -n "$BRAND" ]] || die "品牌文字不能为空"
command -v python3 >/dev/null 2>&1 || die "需要 python3（Ambari Server 主机通常已自带）"
if [[ -n "$LOGO_FILE" && ! -r "$LOGO_FILE" ]]; then
  die "无法读取 logo 文件: $LOGO_FILE"
fi
if [[ "$DRY_RUN" -eq 0 && "$(id -u)" -ne 0 ]]; then
  die "请使用 root 运行（写入 $WEB_ROOT 需要 root 权限）；仅预览可加 --dry-run"
fi
if [[ "$NO_BACKUP" -eq 0 && -z "$BACKUP_DIR" ]]; then
  BACKUP_DIR="/root/ambari-brand-backup-$(date +%Y%m%d-%H%M%S)"
fi

export AMBARI_BRAND="$BRAND"
export AMBARI_LOGO_FILE="$LOGO_FILE"
export AMBARI_WEB_ROOT="$WEB_ROOT"
export AMBARI_VIEWS_ROOT="$VIEWS_ROOT"
export AMBARI_BACKUP_DIR="$BACKUP_DIR"
export AMBARI_NO_BACKUP="$NO_BACKUP"
export AMBARI_DRY_RUN="$DRY_RUN"
export AMBARI_DEFAULT_LOGO_B64
AMBARI_DEFAULT_LOGO_B64=$(cat <<'B64'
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
B64
)
export AMBARI_DEFAULT_LOGO_B64

exec python3 - <<'PY'
import base64
import gzip
import html
import io
import os
import re
import shutil
import stat
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"
BRAND = os.environ.get("AMBARI_BRAND", "")
WEB = Path(os.environ.get("AMBARI_WEB_ROOT", "")).resolve()
VIEWS = Path(os.environ.get("AMBARI_VIEWS_ROOT", "")).resolve()
DRY = os.environ.get("AMBARI_DRY_RUN") == "1"
NO_BACKUP = os.environ.get("AMBARI_NO_BACKUP") == "1"
BACKUP = os.environ.get("AMBARI_BACKUP_DIR", "")
LOGO_FILE = os.environ.get("AMBARI_LOGO_FILE", "")
DEFAULT_B64 = os.environ.get("AMBARI_DEFAULT_LOGO_B64", "")


def die(msg):
    print(f"错误: {msg}", file=sys.stderr)
    sys.exit(1)


def log(msg):
    print(msg, flush=True)


if not BRAND or any(ch in BRAND for ch in '\r\n"\'`\\'):
    die("品牌文字不能为空，且不能包含引号、反斜杠或换行")

if LOGO_FILE:
    try:
        icon = Path(LOGO_FILE).read_bytes()
    except OSError as exc:
        die(f"无法读取 logo 文件 {LOGO_FILE}: {exc}")
else:
    if not DEFAULT_B64:
        die("脚本缺少内嵌 logo 数据")
    icon = base64.b64decode(re.sub(r"\s+", "", DEFAULT_B64))

if not icon.startswith(PNG_SIG) or len(icon) < 24:
    die("logo 不是有效的 PNG 文件")
icon_w, icon_h = struct.unpack(">II", icon[16:24])
new_b64 = base64.b64encode(icon).decode("ascii")
brand_re = re.escape(BRAND)

log(f"目标品牌: {BRAND}")
log(f"使用 logo: {LOGO_FILE or '内嵌默认图标'} ({icon_w}x{icon_h}, {len(icon)} bytes)")
log(f"Ambari Web: {WEB}")
log(f"Ambari Views: {VIEWS}")

if not WEB.is_dir():
    die(f"Ambari Web 根目录不存在: {WEB}")
asset_dir = WEB / "latest" / "assets"
if not asset_dir.is_dir():
    die(f"缺少目录: {asset_dir}")

plan = {}


def add_change(path, data, desc):
    path = Path(path)
    if not path.is_file():
        die(f"缺少文件: {path}")
    try:
        old = path.read_bytes()
    except OSError as exc:
        die(f"无法读取 {path}: {exc}")
    if old == data:
        return
    plan[path.resolve()] = (data, desc)


def sub_or_die(text, pattern, repl, label, min_count=1, flags=0):
    new, n = re.subn(pattern, repl, text, flags=flags)
    if n < min_count:
        die(f"无法定位 {label}（当前 Ambari 版本可能不受支持）")
    return new


# ---------------------------------------------------------------------------
# 1) Latest React UI: hashed JS bundle (embedded logo + brand text) and CSS
# ---------------------------------------------------------------------------
fav_path = WEB / "latest" / "ambari-logo.png"
old_favicon = fav_path.read_bytes() if fav_path.is_file() else None


def patch_react_js(text):
    replaced = {"logo": 0}

    def logo_repl(match):
        try:
            raw = base64.b64decode(match.group(1), validate=True)
        except Exception:
            return match.group(0)
        if raw == icon:
            return match.group(0)
        is_old_logo = old_favicon is not None and raw == old_favicon
        if not is_old_logo and raw.startswith(PNG_SIG) and len(raw) >= 24:
            try:
                is_old_logo = struct.unpack(">II", raw[16:24]) == (64, 64)
            except Exception:
                is_old_logo = False
        if is_old_logo:
            replaced["logo"] += 1
            return "data:image/png;base64," + new_b64
        return match.group(0)

    text = re.sub(r"data:image/png;base64,([A-Za-z0-9+/=]+)", logo_repl, text)
    if replaced["logo"] == 0 and new_b64 not in text:
        die("未找到内嵌的旧 Ambari logo（latest/assets/index-*.js），当前 Ambari 版本可能不受支持")

    # Sidebar logo item: name:r.jsx("div",{className:"fs-4",children:"Ambari"})
    text = sub_or_die(
        text,
        r'(\{id:"logo",icon:r\.jsx\([A-Za-z0-9_$]+,\{src:[A-Za-z0-9_$]+,height:25,width:25\}\),name:r\.jsx\("div",\{className:")fs-(?:4|16)(",\s*children:")(?:Ambari|'
        + brand_re
        + r')("\})',
        lambda m: m.group(1) + "fs-16" + m.group(2) + BRAND + m.group(3),
        "侧边栏 Logo 文字",
    )
    # Login header: image alt + text
    text = sub_or_die(
        text,
        r'(alt:")(?:Ambari|' + brand_re + r')(",className:"logo",height:30)',
        lambda m: m.group(1) + BRAND + m.group(2),
        "登录页 Logo alt",
    )
    text = sub_or_die(
        text,
        r'(className:"logo-text[^"]*",style:\{[^}]*\},children:")(?:Ambari|' + brand_re + r')(")',
        lambda m: m.group(1) + BRAND + m.group(2),
        "登录页品牌文字",
    )
    # Browser titles
    text = sub_or_die(
        text,
        r'(document\.title=")(?:Ambari|' + brand_re + r')(")',
        lambda m: m.group(1) + BRAND + m.group(2),
        "页面标题",
    )
    text = sub_or_die(
        text,
        r'(document\.title=")(?:Ambari|' + brand_re + r')( - Experimental")',
        lambda m: m.group(1) + BRAND + m.group(2),
        "实验模式标题",
    )
    text = sub_or_die(
        text,
        r'(document\.title=`)(?:Ambari|' + brand_re + r')( - \$\{s\}`)',
        lambda m: m.group(1) + BRAND + m.group(2),
        "集群页面标题",
    )
    # About modal heading
    text = sub_or_die(
        text,
        r'(r\.jsx\("h2",\{children:")(?:Apache Ambari|' + brand_re + r')("\}\))',
        lambda m: m.group(1) + BRAND + m.group(2),
        "About 标题",
    )
    return text


js_files = sorted(asset_dir.glob("index-*.js"))
js_seen = False
for js_file in js_files:
    text = js_file.read_text(encoding="utf-8")
    if 'id:"logo"' not in text:
        continue
    js_seen = True
    new_text = patch_react_js(text)
    add_change(js_file, new_text.encode("utf-8"), "React UI JS（内嵌 logo / 品牌文字 / 标题）")
if not js_seen:
    die(f"未在 {asset_dir} 找到包含 id:\"logo\" 的 React 入口 JS")

css_files = sorted(asset_dir.glob("index-*.css"))
css_seen = False
for css_file in css_files:
    text = css_file.read_text(encoding="utf-8")
    if ".console-sidebar img" not in text:
        continue
    css_seen = True

    def css_repl(match):
        rule = match.group(0)
        return ".console-sidebar img{filter:none}" if "brightness(" in rule else rule

    new_text = re.sub(r"\.console-sidebar img\{[^{}]*\}", css_repl, text)
    add_change(css_file, new_text.encode("utf-8"), "React UI CSS（取消侧边栏 logo 变暗）")
if not css_seen:
    die(f"未在 {asset_dir} 找到包含 .console-sidebar img 的 CSS")

# ---------------------------------------------------------------------------
# 2) Classic UI app.js: i18n app.name / subtitle and Apache Ambari text
# ---------------------------------------------------------------------------
classic_js = WEB / "classic" / "javascripts" / "app.js"
if not classic_js.is_file():
    die(f"缺少文件: {classic_js}")
classic = classic_js.read_text(encoding="utf-8")
classic = classic.replace("Apache Ambari", BRAND)
classic = sub_or_die(
    classic,
    r"('app\.name'\s*:\s*')[^']*(')",
    lambda m: m.group(1) + BRAND + m.group(2),
    "Classic app.name",
)
classic = sub_or_die(
    classic,
    r"('app\.name\.subtitle'\s*:\s*')[^']*(')",
    lambda m: m.group(1) + BRAND + " - {0}" + m.group(2),
    "Classic app.name.subtitle",
)
classic = sub_or_die(
    classic,
    r"('app\.name\.subtitle\.experimental'\s*:\s*')[^']*(')",
    lambda m: m.group(1) + BRAND + " Experimental" + m.group(2),
    "Classic 实验模式标题",
)
add_change(classic_js, classic.encode("utf-8"), "Classic UI app.js（品牌文字 / About）")

# ---------------------------------------------------------------------------
# 3) Entry HTML titles
# ---------------------------------------------------------------------------
title_html = html.escape(BRAND, quote=False)
for rel in ("index.html", "latest/index.html", "classic/index.html"):
    page = WEB / rel
    if not page.is_file():
        die(f"缺少文件: {page}")
    text = page.read_text(encoding="utf-8")
    text, n = re.subn(r"<title>.*?</title>", f"<title>{title_html}</title>", text, count=1, flags=re.S)
    if n != 1:
        die(f"{page} 中没有 <title> 标签")
    add_change(page, text.encode("utf-8"), "页面 HTML title")

# ---------------------------------------------------------------------------
# 4) Logo images (+ existing pre-compressed .gz siblings)
# ---------------------------------------------------------------------------
icon_gz = gzip.compress(icon, compresslevel=9, mtime=0)
logo_targets = [
    WEB / "latest" / "ambari-logo.png",
    WEB / "img" / "ambari-logo.png",
    WEB / "img" / "logo.png",
    WEB / "classic" / "img" / "ambari-logo.png",
    WEB / "classic" / "img" / "logo.png",
]
for target in logo_targets:
    if not target.is_file():
        die(f"缺少文件: {target}")
    add_change(target, icon, "Ambari logo")
    gz = target.with_name(target.name + ".gz")
    if gz.is_file():
        try:
            if gzip.decompress(gz.read_bytes()) == icon:
                continue
        except OSError:
            pass
        add_change(gz, icon_gz, "Ambari logo (gzip)")

# ---------------------------------------------------------------------------
# 5) Ambari Admin view: exploded work logo + jar entry
# ---------------------------------------------------------------------------
def patch_admin_jar(raw, jar_path):
    target = "classic/images/logo.png"
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zin:
            if target not in zin.namelist():
                log(f"提示: {jar_path} 中未找到 {target}，跳过")
                return None
            if zin.read(target) == icon:
                return None
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as zout:
                zout.comment = zin.comment
                for info in zin.infolist():
                    data = icon if info.filename == target else zin.read(info.filename)
                    zi = zipfile.ZipInfo(info.filename, info.date_time)
                    zi.compress_type = info.compress_type
                    zi.external_attr = info.external_attr
                    zi.internal_attr = info.internal_attr
                    zi.create_system = info.create_system
                    zi.flag_bits = info.flag_bits
                    zi.extra = info.extra
                    zi.comment = info.comment
                    zout.writestr(zi, data)
            return out.getvalue()
    except (zipfile.BadZipFile, OSError) as exc:
        die(f"无法读取或更新 {jar_path}: {exc}")


if VIEWS.is_dir():
    for work_logo in sorted(VIEWS.glob("work/ADMIN_VIEW*/classic/images/logo.png")):
        add_change(work_logo, icon, "Admin view 已解压 logo")
    jars = sorted(VIEWS.glob("ambari-admin-*.jar"))
    if not jars:
        log(f"提示: {VIEWS} 下未找到 ambari-admin-*.jar，跳过 Admin view jar")
    for jar in jars:
        raw = jar.read_bytes()
        new_raw = patch_admin_jar(raw, jar)
        if new_raw is not None:
            add_change(jar, new_raw, "Admin view jar 内 logo")
else:
    log(f"提示: views 目录不存在（{VIEWS}），跳过 Admin view")

# ---------------------------------------------------------------------------
# Plan / apply
# ---------------------------------------------------------------------------
ordered = sorted(plan)

if not ordered:
    print("无需修改：所有品牌资源已经是目标状态。")
    sys.exit(0)

if DRY:
    for path in ordered:
        data, desc = plan[path]
        print(f"[dry-run] {desc}: {path}")
    print(f"预览完成：共 {len(ordered)} 个文件需要修改（未写入）。")
    sys.exit(0)


def write_atomic(path, data):
    st = path.stat()
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, stat.S_IMODE(st.st_mode))
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except PermissionError:
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


if not NO_BACKUP:
    if not BACKUP:
        die("内部错误：没有备份目录（可使用 --no-backup 或 --backup-dir）")
    backup_root = Path(BACKUP).resolve()
    for path in ordered:
        try:
            rel = path.relative_to("/")
        except ValueError:
            die(f"无法为 {path} 生成备份相对路径")
        dest = backup_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    (backup_root / "README.txt").write_text(
        "ambari-branding.sh 备份\n"
        f"备份时间: {__import__('time').strftime('%Y-%m-%d %H:%M:%S')}\n"
        "本目录包含执行前的原始文件（按绝对路径保存，去掉开头的 /）。\n"
        "恢复方法（root）：将本目录下除 README.txt 外的文件按相对路径覆盖回根目录，例如\n"
        f"  cp -a {backup_root}/usr/. /usr/\n"
        f"  cp -a {backup_root}/var/. /var/\n",
        encoding="utf-8",
    )
    print(f"已备份原文件到: {backup_root}")

for path in ordered:
    data, desc = plan[path]
    write_atomic(path, data)
    print(f"[patched] {desc}: {path}")

print(f"完成：共修改 {len(ordered)} 个文件。")
print("提示：Ambari Server 无需重启；浏览器强制刷新（Ctrl+F5 / Cmd+Shift+R）即可看到新品牌。")

PY
