# GemmaHarness `$$` Batch System Manual

The `$$` Batch System is GemmaHarness's offline, single-line scripted
development fallback. Implemented in `lib/batch_ide.py` (33 directives),
`lib/dollar_directives.py`, and `lib/dbracket_parser.py`.

## 1. Syntax

```text
$$ $create hello.py [[print("hi")]] $run hello.py $clean
```

Hard rules: single line only (no literal newlines), space-separated stages
(no `;;` or `$$$`), inline payloads inside `[[...]]`, Python stages pass
`ast.parse` + `py_compile` before execution.

## 2. Directives (`lib/batch_ide.py`)

- **File / Edit:** `$create`, `$append`, `$edit`, `$clean`, `$clear`
- **Run / Check:** `$run`, `$ast`, `$check`, `$lint`, `$test`, `$bench`, `$fixtrace`
- **Inspect:** `$ls`, `$tree`, `$find`, `$grep`, `$cat`, `$head`, `$tail`, `$show`, `$diff`, `$deps`, `$env`, `$status`
- **Session / Safety:** `$batch`, `$setbatch`, `$history`, `$last`, `$snapshot`, `$restore`, `$undo`, `$redo`, `$help`

## 3. Safe LZMA + Base64 Pattern

```python
import ast, base64, lzma
code = open("patch.py", encoding="utf-8").read()
ast.parse(code)
b64 = base64.b64encode(lzma.compress(code.encode("utf-8"))).decode("ascii")
batch = f"$$ $create patch.py [[import base64,lzma;exec(lzma.decompress(base64.b64decode('{b64}')).decode('utf-8'),{{'__name__':'__main__'}});pass]] $run patch.py"
```

## 4. Safe Contributor Checklist

1. Make patches idempotent (check a marker comment first).
2. Back up before mutating (`backups/pre_<batch>/file.bak`).
3. Prefer `ast` or balanced-paren scanners over naive regexes.
4. Re-seal manifests after editing sealed modules.
5. Dry-run twice in a `TemporaryDirectory` mock before live runs.
6. Respect Frozen G1 in `bin/gharness.py` (lines 200-1131).
