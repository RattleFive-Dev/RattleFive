"""Static rules for the scan stage.

Everything here reads text. Nothing from a scanned repository is ever
extracted to disk, built, imported or executed.
"""
import math
import re

SEV_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}

# Files whose text the pattern rules read.
CODE_EXT = {
    ".rs", ".toml", ".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".bash",
    ".ps1", ".bat", ".cmd", ".c", ".h", ".cc", ".cpp", ".go", ".rb", ".pl", ".lua",
}

# (id, title, regex, severity inside build-time code, severity elsewhere or None)
# "Build-time code" is build.rs, a proc-macro crate and .cargo config: code that
# would run on a developer's machine the moment they build the crate.
PATTERNS = [
    ("exfil", "Known exfiltration endpoint",
     r"(discord(?:app)?\.com/api/webhooks|api\.telegram\.org/bot|pastebin\.com/raw|"
     r"hastebin\.com|transfer\.sh|ngrok(?:-free)?\.(?:io|app)|webhook\.site|requestbin|"
     r"pipedream\.net|interact\.sh|\.oast\.(?:fun|live|me|pro|site|online))",
     "critical", "high"),
    ("shell_dl", "Download-and-run shell pattern",
     r"((?:curl|wget)[^\n|]{0,200}\|\s*(?:sh|bash|zsh|powershell|iex)\b|Invoke-Expression|"
     r"\bIEX\s*\(|powershell(?:\.exe)?\s+-e(?:nc|ncodedcommand)?\s|FromBase64String)",
     "critical", "medium"),
    ("creds", "Touches credential or wallet files",
     r"(\.ssh[/\\]+id_|\.aws[/\\]+credentials|\.git-credentials|\.docker[/\\]+config\.json|"
     r"Login Data|wallet\.dat|\.config[/\\]+solana|\.electrum|Exodus[/\\]|"
     r"nkbihfbeogaeaoehlefnkodbefgpgknn|\.bash_history|\.zsh_history)",
     "critical", "medium"),
    ("net", "Network access",
     r"\b(std::net::|TcpStream|UdpSocket|reqwest::|ureq::|hyper::|curl::|isahc::|attohttpc::|minreq::)",
     "high", None),
    ("secret_env", "Reads secret environment variables",
     r"env::var(?:_os)?\(\s*\"(?:[A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY)[A-Z0-9_]*|"
     r"AWS_[A-Z_]+|GITHUB_TOKEN|NPM_TOKEN|CARGO_REGISTRY_TOKEN|SSH_AUTH_SOCK)\"",
     "high", "low"),
    ("raw_ip", "Hard-coded IP address URL",
     r"https?://(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?/",
     "high", "low"),
    ("dyn_load", "Loads native code at run time",
     r"\b(libloading::|dlopen\s*\(|LoadLibrary[AW]?\s*\()",
     "high", "low"),
    ("proc", "Spawns a process",
     r"\b(?:std::process::)?Command::new\s*\(",
     "low", None),
]
PATTERNS = [(i, t, re.compile(r), b, e) for i, t, r, b, e in PATTERNS]

B64_BLOB = re.compile(r"[A-Za-z0-9+/]{240,}={0,2}")
HEX_ESC_BLOB = re.compile(r"(?:\\x[0-9a-fA-F]{2}){48,}")
BYTE_ARRAY_BLOB = re.compile(r"(?:0x[0-9a-fA-F]{2}\s*,\s*){128,}")

# Crates that typosquats imitate. A dependency one edit away from one of
# these, and not itself on the list, is flagged.
POPULAR_CRATES = {
    "serde", "serde_json", "serde_derive", "tokio", "rand", "regex", "clap", "log",
    "env_logger", "anyhow", "thiserror", "futures", "reqwest", "hyper", "syn", "quote",
    "proc-macro2", "lazy_static", "once_cell", "chrono", "time", "bytes", "itertools",
    "libc", "bitflags", "cfg-if", "memchr", "num", "num-traits", "byteorder", "base64",
    "hex", "sha2", "md5", "uuid", "url", "http", "tracing", "tracing-subscriber",
    "crossbeam", "rayon", "parking_lot", "smallvec", "indexmap", "hashbrown", "ahash",
    "tempfile", "walkdir", "glob", "toml", "yaml-rust", "serde_yaml", "csv", "flate2",
    "zip", "tar", "image", "winapi", "windows", "nix", "async-trait", "axum", "actix-web",
    "warp", "rustls", "openssl", "ring", "dirs", "colored", "indicatif", "crossterm",
    "tui", "ratatui", "nom", "pest", "criterion", "proptest", "ethers", "solana-sdk",
}

# Secrets are never shown in the terminal or stored in the registry.
REDACT = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"xox[abpr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)"),
    re.compile(r"discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]+"),
    re.compile(r"api\.telegram\.org/bot\d+:[A-Za-z0-9_-]+"),
    re.compile(r"[A-Za-z0-9+/=_-]{64,}"),
]


def redact(text):
    for rx in REDACT:
        text = rx.sub(lambda m: f"[redacted {len(m.group(0))} chars]", text)
    return text


def entropy(s):
    if not s:
        return 0.0
    counts = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def near_miss(a, b):
    """True when a is one edit (or a -/_ swap) away from b."""
    if a == b:
        return False
    if a.replace("-", "_") == b.replace("-", "_"):
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        if len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]:
            return True
        return False
    short, long_ = (a, b) if la < lb else (b, a)
    i = j = skipped = 0
    while i < len(short) and j < len(long_):
        if short[i] != long_[j]:
            skipped += 1
            if skipped > 1:
                return False
            j += 1
        else:
            i += 1
            j += 1
    return True


def typosquat_of(dep):
    if dep in POPULAR_CRATES or len(dep) < 4:
        return None
    for p in POPULAR_CRATES:
        if near_miss(dep, p):
            return p
    return None


EXEC_MAGIC = (
    (b"\x7fELF", "ELF executable"),
    (b"\xfe\xed\xfa\xce", "Mach-O executable"),
    (b"\xfe\xed\xfa\xcf", "Mach-O executable"),
    (b"\xce\xfa\xed\xfe", "Mach-O executable"),
    (b"\xcf\xfa\xed\xfe", "Mach-O executable"),
)


def executable_kind(head):
    for magic, kind in EXEC_MAGIC:
        if head.startswith(magic):
            return kind
    if head.startswith(b"MZ") and b"This program cannot be run in DOS mode" in head[:512]:
        return "Windows PE executable"
    return None
