"""Unit tests untuk penerjemah OAL (expressions.py, statements.py, translator.py)."""
from __future__ import annotations

import json
from pathlib import Path

from xtuml_java.ir.model import INTEGER, STRING, Model, TypeRef, XtClass
from xtuml_java.loader.json_loader import load_from_file, load_from_text
from xtuml_java.oal.translator import translate_action

ROOT_DIR = Path(__file__).resolve().parents[1]
PARKING_GATE_PATH = ROOT_DIR / "models" / "parking_gate.json"


def _load_parking_model():
    res = load_from_file(PARKING_GATE_PATH)
    assert res.ok and res.model is not None
    return res.model


def _minimal_oal_model() -> Model:
    return Model(
        package="oaltest",
        classes=[
            XtClass(name="Worker", key_letters="WRK"),
            XtClass(name="Item", key_letters="ITM"),
        ],
    )


def test_oal_entry_gate_handle_vehicle() -> None:
    """Menguji select instances, if not_empty, enum, create object, relate using, dan generate."""
    model = _load_parking_model()
    entry_cls = model.get_class("EntryGate")
    assert entry_cls is not None
    op = entry_cls.operations[0]

    res = translate_action(
        model,
        op.body,
        cls=entry_cls,
        params={p.name: p.type for p in op.params},
        return_type=op.return_type,
        kind="operation",
        indent=2,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "ParkingSlot slot = Store.selectAny(ParkingSlot.class, selected -> (selected.getStatus() == SlotStatus.FREE));" in code
    assert "if (Ops.notEmpty(slot)) {" in code
    assert "slot.setStatus(SlotStatus.OCCUPIED);" in code
    assert "ParkingSession session = new ParkingSession();" in code
    assert 'Relationships.relate("R4", veh, slot, session);' in code
    assert 'Runtime.generate(this, new Event("VehicleDetected"));' in code


def test_oal_exit_gate_navigation_and_string_equality() -> None:
    """Menguji navigasi association class (related by) dan nested if."""
    model = _load_parking_model()
    exit_cls = model.get_class("ExitGate")
    assert exit_cls is not None
    op = exit_cls.operations[0]

    res = translate_action(
        model,
        op.body,
        cls=exit_cls,
        params={p.name: p.type for p in op.params},
        return_type=op.return_type,
        kind="operation",
        indent=2,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert 'ParkingSession session = Ops.one(Relationships.navigate(veh, "R4", ParkingSession.class, null));' in code
    assert 'ParkingSlot slot = Ops.one(Relationships.navigate(veh, "R4", ParkingSlot.class, null));' in code
    assert 'Runtime.generate(session, new Event("Exited"));' in code


def test_oal_select_one_from_instances_uses_exactly_one_selection() -> None:
    model = _load_parking_model()
    gate_cls = model.get_class("Gate")
    assert gate_cls is not None

    res = translate_action(
        model,
        ["select one gate from instances of Gate where selected.isOpen == true;"],
        cls=gate_cls,
    )

    assert res.todos == []
    assert (
        "Gate gate = Store.selectOne(Gate.class, "
        "selected -> (selected.getIsOpen() == Ops.bool(true)));"
    ) in "\n".join(res.lines)


def test_oal_state_action_rcvd_evt_and_string_eq() -> None:
    """Menguji pembacaan rcvd_evt.param dan perbandingan string via Ops.eq."""
    model = _load_parking_model()
    gate_cls = model.get_class("Gate")
    assert gate_cls is not None

    oal = [
        'if (self.gateId == "GATE-1" and rcvd_evt.code > 0)',
        '  self.isOpen = true;',
        'else',
        '  self.isOpen = false;',
        'end if;',
    ]
    res = translate_action(
        model,
        oal,
        cls=gate_cls,
        params={"code": INTEGER},
        kind="state",
        indent=2,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert 'Ops.eq(this.getGateId(), "GATE-1")' in code
    assert '((Integer) rcvd_evt.get("code")) > 0' in code
    assert "this.setIsOpen(Ops.bool(true));" in code


def test_oal_while_loop_and_unary_numeric_signs() -> None:
    model = _load_parking_model()
    lot_cls = model.get_class("ParkingLot")
    assert lot_cls is not None

    res = translate_action(
        model,
        [
            "remaining = -capacity;",
            "difference = remaining - -capacity;",
            "while (remaining < 0)",
            "  remaining = remaining + 1;",
            "end while;",
            "positive = +remaining;",
        ],
        cls=lot_cls,
        params={"capacity": INTEGER},
        kind="operation",
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "int remaining = (-capacity);" in code
    assert "int difference = (remaining - (-capacity));" in code
    assert "while ((remaining < 0)) {" in code
    assert "remaining = (remaining + 1);" in code
    assert "int positive = (+remaining);" in code


def test_oal_inline_statements_loop_control_and_invoke() -> None:
    model = _load_parking_model()
    entry_cls = model.get_class("EntryGate")
    assert entry_cls is not None
    vehicle_type = TypeRef("inst_ref", "Vehicle")

    res = translate_action(
        model,
        [
            "remaining = 2; remaining = remaining + 1;",
            "while (remaining > 0)",
            "if (remaining == 1)",
            "continue;",
            "end if;",
            "remaining = remaining - 1; break;",
            "end while;",
            "invoke self.handleVehicle(veh);",
        ],
        cls=entry_cls,
        params={"veh": vehicle_type},
        kind="operation",
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "int remaining = 2;" in code
    assert "while ((remaining > 0)) {" in code
    assert "continue;" in code
    assert "break;" in code
    assert "this.handleVehicle(veh);" in code


def test_oal_statement_lexer_preserves_string_semicolons_and_not_call_syntax() -> None:
    model = _load_parking_model()
    gate_cls = model.get_class("Gate")
    assert gate_cls is not None

    res = translate_action(
        model,
        ['self.gateId = "G-1;A";', "if not(self.isOpen)", "end if;"],
        cls=gate_cls,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert 'this.setGateId("G-1;A");' in code
    assert "if ((!this.getIsOpen())) {" in code


def test_oal_named_operation_arguments_and_boolean_condition_validation() -> None:
    model = _load_parking_model()
    entry_cls = model.get_class("EntryGate")
    assert entry_cls is not None

    res = translate_action(
        model,
        [
            "self.handleVehicle(veh: vehicle);",
            "if (1)",
            "  self.handleVehicle(vehicle);",
            "end if;",
        ],
        cls=entry_cls,
        params={"vehicle": TypeRef("inst_ref", "Vehicle")},
        kind="operation",
    )

    assert "this.handleVehicle(vehicle);" in "\n".join(res.lines)
    assert len(res.todos) == 1
    assert "Kondisi if harus bertipe boolean" in res.todos[0]


def test_oal_named_arguments_are_ordered_and_event_params_are_checked() -> None:
    model_data = {
        "package": "oalargs",
        "classes": [
            {
                "name": "Worker",
                "operations": [
                    {
                        "name": "combine",
                        "params": [
                            {"name": "left", "type": "integer"},
                            {"name": "right", "type": "integer"},
                        ],
                        "return_type": "integer",
                    },
                    {
                        "name": "run",
                        "return_type": "integer",
                        "body": ["return self.combine(right: 2, left: 1);"],
                    },
                    {
                        "name": "send",
                        "params": [{"name": "amount", "type": "integer"}],
                        "body": ["generate Worker:Changed(amount: amount) to self;"],
                    },
                ],
                "state_machine": {
                    "initial": "Idle",
                    "states": ["Idle"],
                    "events": [
                        {"name": "Changed", "params": [{"name": "amount", "type": "integer"}]}
                    ],
                    "transitions": [],
                },
            }
        ],
    }
    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None
    worker = loaded.model.get_class("Worker")
    assert worker is not None

    run_op = worker.operations[1]
    run_result = translate_action(loaded.model, run_op.body, cls=worker, return_type=run_op.return_type)
    assert run_result.todos == []
    assert "return this.combine(1, 2);" in "\n".join(run_result.lines)

    send_op = worker.operations[2]
    send_result = translate_action(
        loaded.model,
        send_op.body,
        cls=worker,
        params={param.name: param.type for param in send_op.params},
    )
    assert send_result.todos == []
    assert 'Event.of("Changed", "amount", amount)' in "\n".join(send_result.lines)

    bad_event = translate_action(loaded.model, ["generate Worker:Changed() to self;"], cls=worker)
    assert len(bad_event.todos) == 1
    assert "parameter berikut belum diberikan" in bad_event.todos[0]

    bad_event_type = translate_action(
        loaded.model,
        ['generate Worker:Changed(amount: "not-an-integer") to self;'],
        cls=worker,
    )
    assert len(bad_event_type.todos) == 1
    assert "Tipe argumen untuk event" in bad_event_type.todos[0]


def test_oal_rejects_type_incompatible_assignments() -> None:
    model = _load_parking_model()
    gate_cls = model.get_class("Gate")
    assert gate_cls is not None

    res = translate_action(model, ['self.isOpen = "yes";'], cls=gate_cls)

    assert len(res.todos) == 1
    assert "Tipe nilai tidak cocok dengan atribut 'isOpen'" in res.todos[0]

def test_oal_unknown_statement_falls_back_to_todo_comment() -> None:
    """Baris OAL yang tidak dikenali menghasilkan komentar // TODO tanpa memicu crash."""
    model = _load_parking_model()
    lot_cls = model.get_class("ParkingLot")
    assert lot_cls is not None

    oal = [
        'self.name = "Central";',
        "invoke magic_unsupported_syntax(123);",
        "self.capacity = 100;",
    ]
    res = translate_action(model, oal, cls=lot_cls, kind="operation", indent=2)

    assert len(res.todos) == 1
    assert "invoke magic_unsupported_syntax(123);" in res.todos[0]
    code = "\n".join(res.lines)
    assert 'this.setName("Central");' in code
    assert "// TODO: invoke magic_unsupported_syntax(123);" in code
    assert "this.setCapacity(100);" in code


def test_oal_collection_builtins_translate_for_instance_references() -> None:
    """empty/not_empty/cardinality hanya menerima referensi instance dan set instance."""
    model = _minimal_oal_model()
    gate = model.get_class("Worker")
    assert gate is not None

    res = translate_action(
        model,
        [
            "select many slots from instances of Item;",
            "if (not_empty slots and cardinality(slots) > 0)",
            "  selectedFlag = empty(self);",
            "end if;",
        ],
        cls=gate,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "Ops.notEmpty(slots)" in code
    assert "Ops.cardinality(slots)" in code
    assert "Ops.empty(this)" in code


def test_oal_collection_builtins_reject_primitive_values() -> None:
    model = _minimal_oal_model()
    gate = model.get_class("Worker")
    assert gate is not None

    res = translate_action(
        model,
        ["count = cardinality(5);", "flag = not_empty(true);"],
        cls=gate,
    )

    assert len(res.todos) == 2
    assert all("memerlukan referensi instance atau kumpulan instance" in todo for todo in res.todos)


def test_oal_keywords_are_case_insensitive() -> None:
    model = _minimal_oal_model()
    gate = model.get_class("Worker")
    assert gate is not None

    res = translate_action(
        model,
        [
            "SELECT MANY items FROM INSTANCES OF Item;",
            "IF (NOT_EMPTY items AND NOT FALSE AND TRUE)",
            "  CREATE OBJECT INSTANCE item OF Item;",
            "ELSE",
            "  count = 0;",
            "END IF;",
        ],
        cls=gate,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "List<Item> items = Store.selectMany(Item.class, null);" in code
    assert "if (((Ops.notEmpty(items) && (!Ops.bool(false))) && Ops.bool(true))) {" in code
    assert "Item item = new Item();" in code
    assert "} else {" in code


def test_oal_bridge_syntax_is_reported_as_unsupported() -> None:
    """Bridge adalah bagian OAL, tetapi belum ada deklarasi external entity di model proyek."""
    model = _minimal_oal_model()
    gate = model.get_class("Worker")
    assert gate is not None

    res = translate_action(model, ["bridge CLOCK::current_date();"], cls=gate)

    assert len(res.todos) == 1
    assert "bridge CLOCK::current_date();" in res.todos[0]
    assert all("// TODO:" in line for line in res.lines)


def test_oal_send_message_uses_interface_contract_and_required_port() -> None:
    model_data = {
        "package": "messagetest",
        "interfaces": [
            {
                "name": "OrderService",
                "messages": [
                    {"name": "CancelOrder", "params": [{"name": "orderId", "type": "string"}]}
                ],
            }
        ],
        "classes": [
            {
                "name": "Payment",
                "key_letters": "PAY",
                "ports": [{"name": "orders", "interface": "OrderService", "direction": "required"}],
                "operations": [
                    {
                        "name": "cancel",
                        "params": [{"name": "id", "type": "string"}],
                        "body": ["send OrderService::CancelOrder(orderId: param.id);"],
                    }
                ],
            }
        ],
    }
    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None
    payment = loaded.model.get_class("Payment")
    assert payment is not None

    result = translate_action(
        loaded.model,
        payment.operations[0].body,
        cls=payment,
        params={param.name: param.type for param in payment.operations[0].params},
    )

    assert result.todos == []
    assert 'MessageBus.send("OrderService", Event.of("CancelOrder", "orderId", id));' in "\n".join(result.lines)


def test_oal_send_rejects_unknown_message_and_wrong_argument_type() -> None:
    model_data = {
        "package": "messagevalidation",
        "interfaces": [{"name": "OrderService", "messages": [{"name": "CancelOrder", "params": [{"name": "orderId", "type": "string"}]}]}],
        "classes": [
            {"name": "Payment", "key_letters": "PAY", "ports": [{"name": "orders", "interface": "OrderService", "direction": "required"}]}
        ],
    }
    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None
    payment = loaded.model.get_class("Payment")
    assert payment is not None

    unknown = translate_action(loaded.model, ["send OrderService::Refund();"], cls=payment)
    wrong_type = translate_action(loaded.model, ["send OrderService::CancelOrder(orderId: 7);"], cls=payment)

    assert len(unknown.todos) == 1
    assert "tidak ditemukan pada interface" in unknown.todos[0]
    assert len(wrong_type.todos) == 1
    assert "Tipe argumen untuk message" in wrong_type.todos[0]
