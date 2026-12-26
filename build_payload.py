"""dist/MelodiCore klasörünü payload.zip içine paketler.

Paket içine küçük bir `_version.txt` yazılır. Başlatıcı bu dosyayı okuyup
sürümü anlar; böylece her açılışta yüzlerce megabaytlık paketi baştan
özetlemek gerekmez.

Kullanım:  python build_payload.py [kaynak_klasör] [çıktı_dosyası]
"""

from __future__ import annotations

import hashlib
import sys
import zipfile
from pathlib import Path

VERSION_MEMBER = "_version.txt"


def main(argv: list[str]) -> int:
    source = Path(argv[1]) if len(argv) > 1 else Path("dist") / "MelodiCore"
    output = Path(argv[2]) if len(argv) > 2 else Path("payload.zip")

    if not source.is_dir():
        print(f"Klasör yok: {source}")
        return 1

    count = 0
    fingerprint: list[str] = []
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(source.rglob("*")):
            if not path.is_file():
                continue
            stat = path.stat()
            fingerprint.append(
                f"{path.relative_to(source).as_posix()}:{stat.st_size}:{stat.st_mtime_ns}"
            )
            archive.write(path, path.relative_to(source).as_posix())
            count += 1

        archive.writestr(
            VERSION_MEMBER, hashlib.sha256("\n".join(fingerprint).encode()).hexdigest()
        )

    print(f"{count} dosya paketlendi: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
