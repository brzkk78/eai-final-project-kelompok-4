"""Generate stub gRPC dari contracts/capacity.proto.

Dijalankan otomatis saat Docker build dan manual sebelum run lokal.
"""

import os
import pathlib
import sys

from grpc_tools import protoc


def main() -> int:
    app_dir = pathlib.Path(__file__).resolve().parent.parent
    contracts_dir = pathlib.Path(
        os.environ.get("CONTRACTS_DIR", app_dir.parent / "contracts")
    )
    out_dir = app_dir / "app" / "pb"
    out_dir.mkdir(parents=True, exist_ok=True)
    proto_file = contracts_dir / "capacity.proto"
    if not proto_file.exists():
        print(f"file proto tidak ditemukan: {proto_file}", file=sys.stderr)
        return 1

    result = protoc.main(
        [
            "grpc_tools.protoc",
            f"-I{contracts_dir}",
            f"--python_out={out_dir}",
            f"--grpc_python_out={out_dir}",
            str(proto_file),
        ]
    )
    if result != 0:
        return result

    # protoc menghasilkan import absolut; ubah agar berjalan sebagai package.
    grpc_file = out_dir / "capacity_pb2_grpc.py"
    source = grpc_file.read_text(encoding="utf-8")
    source = source.replace(
        "import capacity_pb2 as capacity__pb2",
        "from . import capacity_pb2 as capacity__pb2",
    )
    grpc_file.write_text(source, encoding="utf-8")
    (out_dir / "__init__.py").touch()
    print(f"stub gRPC dibuat di {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
