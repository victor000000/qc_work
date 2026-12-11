"""Build the 0.9.3 diagnostic from a supported QCAlgorithm source and capture plan."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from strategies.sstrangle.poc.v092.build_probe import build as assemble_v092


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build(base, plan, out, extras=()):
    base, plan, out = map(Path, (base, plan, out))
    if out.exists():
        raise ValueError("A new output directory is required")
    if "_v093" in base.read_text():
        raise ValueError("Base uses a reserved 0.9.3 identifier")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temporary:
        # Reuse the frozen weaver's static validation and indentation rules.
        # It rejects any base containing _v092, so these hooks are assembler-owned.
        staged = Path(temporary) / "v092"
        old = assemble_v092(base, plan, staged)
        source = (staged / "main.py").read_text().replace("_v092", "_v093")
        for callback, argument in (("on_order_event", "event"), ("on_margin_call", "requests")):
            old_hook = f"self._v093_probe.observe(self, {callback!r})"
            if source.count(old_hook) != 1:
                raise ValueError(f"Unexpected generated hook for {callback}")
            source = source.replace(old_hook, f"self._v093_probe.observe(self, {callback!r}, {argument})")
        sources = {
            "main.py": source.encode(),
            "margin_probe_v093.py": Path(__file__).with_name("margin_probe.py").read_bytes(),
        }
        for item in extras:
            path = Path(item)
            if (path.suffix != ".py" or not path.stem.isidentifier()
                    or path.name.casefold() in {key.casefold() for key in sources}):
                raise ValueError(f"Invalid or duplicate project file {path.name}")
            sources[path.name] = path.read_bytes()
        ready = Path(temporary) / "ready"
        ready.mkdir()
        for name, data in sources.items():
            if len(data) >= 32_000:
                raise ValueError(f"Source exceeds the campaign file limit: {name}")
            compile(data, name, "exec")
            (ready / name).write_bytes(data)
        manifest = {
            "version": "0.9.3", "receipt_format": "readable summaries",
            "base_sha256": old["base_sha256"], "plan_sha256": old["plan_sha256"],
            "plan": old["plan"], "files": {name: digest(raw) for name, raw in sources.items()},
        }
        (ready / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        ready.rename(out)
    return manifest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "plan", "out"):
        cli.add_argument("--" + name, type=Path, required=True)
    cli.add_argument("--extra", type=Path, action="append", default=[])
    args = cli.parse_args()
    print(json.dumps(build(args.base, args.plan, args.out, args.extra), indent=2))
