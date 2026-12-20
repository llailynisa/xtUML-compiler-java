"""End-to-end tests: kompilasi hasil generate ke bytecode Java (javac) & eksekusi runtime."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from xtuml_java.cli import run_cli
from xtuml_java.generator.emitter import generate_project, write_project
from xtuml_java.loader.json_loader import load_from_file, load_from_text

ROOT_DIR = Path(__file__).resolve().parents[1]
ECOMMERS_SCHEMA_PATH = ROOT_DIR / "models" / "ecommers_schema.json"

HAS_JDK = shutil.which("javac") is not None and shutil.which("java") is not None


@pytest.mark.skipif(not HAS_JDK, reason="JDK (javac/java) tidak tersedia di PATH")
def test_ecommers_schema_compiles_and_runs_end_to_end(tmp_path: Path) -> None:
    """models/ecommers_schema.json -> generate single-file Java -> javac -> java shop.Main."""
    out_dir = tmp_path / "out"
    exit_code = run_cli([str(ECOMMERS_SCHEMA_PATH), "-o", str(out_dir), "--compile", "--run"])
    assert exit_code == 0

    pkg_dir = out_dir / "shop"
    # Hanya satu file sumber .java yang dihasilkan
    assert [p.name for p in pkg_dir.glob("*.java")] == ["Main.java"]

    # Namun semua kelas tetap dikompilasi menjadi file .class masing-masing oleh javac
    expected_classes = [
        "PaymentMethod",
        "ProductCategory",
        "Customer",
        "Product",
        "Order",
        "OrderLine",
        "Payment",
        "CardPayment",
        "BankTransfer",
        "Shipment",
        "ModelSetup",
        "Main",
    ]
    for cname in expected_classes:
        assert (pkg_dir / f"{cname}.class").exists(), f"Bytecode {cname}.class tidak terbentuk"


@pytest.mark.skipif(not HAS_JDK, reason="JDK (javac/java) tidak tersedia di PATH")
def test_cardinality_violation_throws_exception_at_runtime(tmp_path: Path) -> None:
    """Memastikan pelanggaran batas atas multiplisitas melempar CardinalityViolationException."""
    model_data = {
        "package": "cardtest",
        "classes": [
            {"name": "Owner", "key_letters": "OWN", "attributes": [{"name": "name", "type": "string"}]},
            {"name": "Pet", "key_letters": "PET", "attributes": [{"name": "name", "type": "string"}]},
        ],
        "relationships": [
            {
                "rel_id": "R1",
                "kind": "binary",
                "ends": [
                    {"class_name": "Owner", "multiplicity": "1", "phrase": "owns"},
                    {"class_name": "Pet", "multiplicity": "1", "phrase": "owned by"},
                ],
            }
        ],
        "scenario": [
            "create object instance o of OWN;",
            "create object instance p1 of PET;",
            "create object instance p2 of PET;",
            "relate o to p1 across R1;",
            "relate o to p2 across R1;",
        ],
    }

    res = load_from_text(json.dumps(model_data))
    assert res.ok and res.model is not None

    out_dir = tmp_path / "out"
    proj = generate_project(res.model)
    written = write_project(proj, out_dir)

    cproc = subprocess.run(["javac", *[str(p) for p in written]], capture_output=True, text=True)
    assert cproc.returncode == 0, cproc.stderr

    rproc = subprocess.run(["java", "-cp", str(out_dir), "cardtest.Main"], capture_output=True, text=True)
    assert rproc.returncode != 0
    assert "Pelanggaran kardinalitas" in rproc.stdout or "CardinalityViolationException" in rproc.stderr


@pytest.mark.skipif(not HAS_JDK, reason="JDK (javac/java) tidak tersedia di PATH")
def test_unrecognized_oal_todo_still_passes_javac(tmp_path: Path) -> None:
    """Baris OAL yang tidak dikenal menghasilkan // TODO dan tetap lolos kompilasi javac."""
    model_data = {
        "package": "todotest",
        "classes": [
            {
                "name": "Box",
                "key_letters": "BOX",
                "attributes": [{"name": "label", "type": "string"}],
                "operations": [
                    {
                        "name": "doWork",
                        "return_type": "void",
                        "body": [
                            'self.label = "OK";',
                            "unsupported_custom_command x y z;",
                        ],
                    }
                ],
            }
        ],
        "scenario": [
            "create object instance b of BOX;",
            "b.doWork();",
        ],
    }

    res = load_from_text(json.dumps(model_data))
    assert res.ok and res.model is not None

    out_dir = tmp_path / "out"
    proj = generate_project(res.model)
    assert len(proj.todos) == 1

    written = write_project(proj, out_dir)
    cproc = subprocess.run(["javac", *[str(p) for p in written]], capture_output=True, text=True)
    assert cproc.returncode == 0, cproc.stderr


@pytest.mark.skipif(not HAS_JDK, reason="JDK (javac/java) tidak tersedia di PATH")
def test_oal_while_and_unary_arithmetic_compile(tmp_path: Path) -> None:
    model_data = {
        "package": "oalcore",
        "classes": [
            {
                "name": "Counter",
                "operations": [
                    {
                        "name": "normalize",
                        "params": [{"name": "value", "type": "integer"}],
                        "return_type": "integer",
                        "body": [
                            "result = -value;",
                            "while (result < 0)",
                            "  result = result + 1;",
                            "end while;",
                            "return +result;",
                        ],
                    },
                    {
                        "name": "findItem",
                        "body": ["select one item from instances of Item where selected.value == 1;"],
                    },
                ],
            },
            {"name": "Item", "attributes": [{"name": "value", "type": "integer"}]},
        ],
        "scenario": [
            "create object instance counter of Counter;",
            "create object instance item of Item;",
            "item.value = 1;",
            "counter.findItem();",
        ],
    }

    res = load_from_text(json.dumps(model_data))
    assert res.ok and res.model is not None

    written = write_project(generate_project(res.model), tmp_path / "out")
    cproc = subprocess.run(["javac", *[str(p) for p in written]], capture_output=True, text=True)
    assert cproc.returncode == 0, cproc.stderr
    rproc = subprocess.run(
        ["java", "-cp", str(tmp_path / "out"), "oalcore.Main"],
        capture_output=True,
        text=True,
    )
    assert rproc.returncode == 0, rproc.stderr


@pytest.mark.skipif(not HAS_JDK, reason="JDK (javac/java) tidak tersedia di PATH")
def test_real_date_and_timestamp_generate_compilable_java(tmp_path: Path) -> None:
    model_data = {
        "package": "typedcompile",
        "classes": [
            {
                "name": "Record",
                "attributes": [
                    {"name": "amount", "type": "real"},
                    {"name": "createdOn", "type": "date"},
                    {"name": "createdAt", "type": "timestamp"},
                ],
                "operations": [
                    {
                        "name": "adjust",
                        "params": [{"name": "delta", "type": "real"}],
                        "body": [
                            "self.amount = self.amount + param.delta;",
                            'self.createdOn = date("2026-12-19");',
                            'self.createdAt = timestamp("2026-12-20T02:35:00Z");',
                            "self.amount = self.amount / 3;",
                        ],
                    }
                ],
            }
        ],
        "scenario": [
            "create object instance record of Record;",
            "record.amount = 1.25;",
            "record.adjust(0.5);",
        ],
    }

    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None
    generated = write_project(generate_project(loaded.model), tmp_path / "out")
    compile_result = subprocess.run(["javac", *[str(path) for path in generated]], capture_output=True, text=True)
    assert compile_result.returncode == 0, compile_result.stderr


@pytest.mark.skipif(not HAS_JDK, reason="JDK (javac/java) tidak tersedia di PATH")
def test_bridge_transform_class_and_creator_events_compile_and_run(tmp_path: Path) -> None:
    model_data = {
        "package": "oal52",
        "classes": [
            {
                "name": "Counter",
                "key_letters": "CNT",
                "state_machine": {
                    "scope": "assigner",
                    "initial": "Waiting",
                    "states": [{"name": "Waiting"}, {"name": "Active"}],
                    "events": [{"name": "Activate"}],
                    "transitions": [{"source": "Waiting", "event": "Activate", "target": "Active"}],
                },
            },
            {
                "name": "Item",
                "key_letters": "ITM",
                "attributes": [{"name": "amount", "type": "integer"}],
                "state_machine": {
                    "initial": "New",
                    "states": [
                        {"name": "New"},
                        {"name": "Created", "action": ["self.amount = rcvd_evt.amount;"]},
                    ],
                    "events": [{
                        "name": "Create item",
                        "label": "I1",
                        "params": [{"name": "amount", "type": "integer"}],
                    }],
                    "transitions": [{"source": "New", "event": "Create item", "target": "Created"}],
                },
            },
            {
                "name": "Controller",
                "operations": [{
                    "name": "launch",
                    "params": [{"name": "value", "type": "integer"}],
                    "return_type": "integer",
                    "body": [
                        "raw = bridge MathOps::abs(param.value);",
                        "normalized = transform Controller::normalize(raw);",
                        "generate CNT:Activate() to CNT class for 1;",
                        "generate I1: 'Create item' (amount: normalized) to ITM creator;",
                        "create event instance second of I1: 'Create item' (amount: normalized);",
                        "generate second to ITM creator;",
                        "return normalized;",
                    ],
                }],
            },
        ],
        "external_entities": [{
            "name": "MathOps",
            "java_class": "java.lang.Math",
            "bridges": [{
                "name": "abs",
                "params": [{"name": "value", "type": "integer"}],
                "return_type": "integer",
            }],
        }],
        "transforms": [{
            "class_name": "Controller",
            "name": "normalize",
            "java_class": "java.lang.Math",
            "java_method": "abs",
            "params": [{"name": "value", "type": "integer"}],
            "return_type": "integer",
        }],
        "scenario": [
            "create object instance controller of Controller;",
            "controller.launch(-5);",
        ],
    }

    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None, loaded.errors
    out_dir = tmp_path / "out"
    written = write_project(generate_project(loaded.model), out_dir)
    compile_result = subprocess.run(["javac", *[str(path) for path in written]], capture_output=True, text=True)
    assert compile_result.returncode == 0, compile_result.stderr

    run_result = subprocess.run(["java", "-cp", str(out_dir), "oal52.Main"], capture_output=True, text=True)
    assert run_result.returncode == 0, run_result.stderr
    assert "Counter#" in run_result.stdout and "-> Active" in run_result.stdout
    assert "Item#" in run_result.stdout and "-> Created" in run_result.stdout


@pytest.mark.skipif(not HAS_JDK, reason="JDK (javac/java) tidak tersedia di PATH")
def test_interface_port_send_compiles_and_publishes_message(tmp_path: Path) -> None:
    model_data = {
        "package": "messageruntime",
        "interfaces": [
            {"name": "OrderService", "messages": [{"name": "CancelOrder", "params": [{"name": "orderId", "type": "string"}]}]}
        ],
        "classes": [
            {
                "name": "Payment",
                "key_letters": "PAY",
                "ports": [{"name": "orders", "interface": "OrderService", "direction": "required"}],
                "operations": [{"name": "cancel", "body": ['send OrderService::CancelOrder(orderId: "p-1");']}],
            }
        ],
        "scenario": ["create object instance payment of PAY;", "payment.cancel();"],
    }
    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None

    out_dir = tmp_path / "out"
    written = write_project(generate_project(loaded.model), out_dir)
    compile_result = subprocess.run(["javac", *[str(path) for path in written]], capture_output=True, text=True)
    assert compile_result.returncode == 0, compile_result.stderr

    run_result = subprocess.run(
        ["java", "-cp", str(out_dir), "messageruntime.Main"],
        capture_output=True,
        text=True,
    )
    assert run_result.returncode == 0, run_result.stderr
    assert "message OrderService::CancelOrder{orderId=p-1}" in run_result.stdout
