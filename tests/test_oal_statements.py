"""Unit tests untuk penerjemah OAL (expressions.py, statements.py, translator.py)."""
from __future__ import annotations

import json
from pathlib import Path

from xtuml_java.ir.model import (
    INTEGER,
    STRING,
    Attribute,
    Model,
    Multiplicity,
    Operation,
    Parameter,
    Relationship,
    RelEnd,
    TypeRef,
    XtClass,
    OAL_KEYWORDS,
)
from xtuml_java.loader.json_loader import load_from_file, load_from_text
from xtuml_java.oal.translator import translate_action

ROOT_DIR = Path(__file__).resolve().parents[1]
ECOMMERS_SCHEMA_PATH = ROOT_DIR / "models" / "ecommers_schema.json"


def _load_ecommers_model():
    res = load_from_file(ECOMMERS_SCHEMA_PATH)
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


def test_oal_order_compute_total_navigates_association_class() -> None:
    """Menguji navigasi association class dan loop pada operasi Order.computeTotal."""
    model = _load_ecommers_model()
    order = model.get_class("Order")
    assert order is not None
    op = next(operation for operation in order.operations if operation.name == "computeTotal")

    res = translate_action(
        model,
        op.body,
        cls=order,
        params={p.name: p.type for p in op.params},
        return_type=op.return_type,
        kind="operation",
        indent=2,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "int total = 0;" in code
    assert 'List<OrderLine> lines = Relationships.navigate(this, "R3", OrderLine.class, null);' in code
    assert "for (OrderLine line : lines) {" in code
    assert "total = (total + (line.getQuantity() * line.getUnitPriceCents()));" in code
    assert "return total;" in code


def test_oal_order_paid_state_updates_product_and_generates_event() -> None:
    model = _load_ecommers_model()
    order = model.get_class("Order")
    assert order is not None and order.state_machine is not None
    paid_state = next(state for state in order.state_machine.states if state.name == "Paid")

    res = translate_action(
        model,
        paid_state.action,
        cls=order,
        kind="state",
        indent=2,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert 'Product prod = Ops.one(Relationships.navigate(line, "R3", Product.class, null));' in code
    assert "prod.setStock((prod.getStock() - line.getQuantity()));" in code
    assert 'Runtime.generate(this, new Event("Pack"));' in code


def test_oal_select_one_from_instances_uses_exactly_one_selection() -> None:
    model = _load_ecommers_model()
    order = model.get_class("Order")
    assert order is not None

    res = translate_action(
        model,
        ["select one product from instances of Product where selected.stock > 0;"],
        cls=order,
    )

    assert res.todos == []
    assert (
        "Product product = Store.selectOne(Product.class, "
        "selected -> (selected.getStock() > 0));"
    ) in "\n".join(res.lines)


def test_oal_state_action_rcvd_evt_and_string_eq() -> None:
    """Menguji pembacaan rcvd_evt.param dan perbandingan string via Ops.eq."""
    model = _load_ecommers_model()
    gate_cls = model.get_class("Order")
    assert gate_cls is not None

    oal = [
        'if (self.orderNo == "ORD-1" and rcvd_evt.code > 0)',
        "  self.daysSinceDelivery = 1;",
        "  senderRef = SENDER;",
        'else',
        "  self.daysSinceDelivery = 0;",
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
    assert 'Ops.eq(this.getOrderNo(), "ORD-1")' in code
    assert '((Integer) rcvd_evt.get("code")) > 0' in code
    assert "XtumlObject senderRef = Runtime.sender();" in code
    assert "this.setDaysSinceDelivery(1);" in code


def test_oal_create_event_instance_with_target_then_generate_event() -> None:
    loaded = load_from_text(
        '{"package":"eventtarget","classes":['
        '{"name":"Door","key_letters":"DOOR","attributes":[],"operations":[],'
        '"state_machine":{"initial":"Idle","states":[{"name":"Idle","action":[]}],'
        '"events":[{"name":"Unlock","params":[]}],"transitions":[]}},'
        '{"name":"Controller","key_letters":"CTRL","attributes":[],"operations":[]}'
        ']}'
    )
    assert loaded.ok and loaded.model is not None
    controller = loaded.model.get_class("Controller")
    assert controller is not None

    result = translate_action(
        loaded.model,
        [
            "create object instance door of DOOR;",
            "create event instance evt of Door:Unlock() to door;",
            "generate evt;",
        ],
        cls=controller,
        kind="scenario",
        indent=0,
    )

    assert result.todos == []
    assert "Event evt = new Event(\"Unlock\");" in result.lines
    assert "Runtime.generate(door, evt);" in result.lines


def test_oal_generate_event_to_sender_in_state_action() -> None:
    loaded = load_from_text(
        '{"package":"sendertarget","classes":['
        '{"name":"Door","key_letters":"DOOR","attributes":[],"operations":[],'
        '"state_machine":{"initial":"Idle","states":[{"name":"Idle","action":[]}],'
        '"events":[{"name":"Unlock","params":[]}],"transitions":[]}},'
        '{"name":"Source","key_letters":"SRC","attributes":[],"operations":[],'
        '"state_machine":{"initial":"Idle","states":[{"name":"Idle","action":[]}],'
        '"events":[],"transitions":[]}}'
        ']}'
    )
    assert loaded.ok and loaded.model is not None
    source = loaded.model.get_class("Source")
    assert source is not None

    result = translate_action(
        loaded.model,
        ["generate Door:Unlock() to sender;"],
        cls=source,
        kind="state",
        indent=0,
    )

    assert result.todos == []
    assert result.lines == ['Runtime.generate(Runtime.sender(), new Event("Unlock"));']


def test_oal_while_loop_and_unary_numeric_signs() -> None:
    model = _load_ecommers_model()
    lot_cls = model.get_class("Order")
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


def test_oal_real_arithmetic_and_date_literal() -> None:
    loaded = load_from_text(
        '{"package":"typed","classes":[{"name":"Record","attributes":'
        '[{"name":"amount","type":"real"},{"name":"createdOn","type":"date"}]}]}'
    )
    assert loaded.ok and loaded.model is not None
    record = loaded.model.get_class("Record")
    assert record is not None

    result = translate_action(
        loaded.model,
        [
            "self.amount = self.amount / 3.0;",
            'self.createdOn = date("2026-12-19");',
            "isLarge = self.amount > 1.25;",
        ],
        cls=record,
    )

    assert result.todos == []
    code = "\n".join(result.lines)
    assert "this.setAmount((this.getAmount() / 3.0));" in code
    assert 'this.setCreatedOn(LocalDate.parse("2026-12-19"));' in code
    assert "boolean isLarge = (this.getAmount() > 1.25);" in code


def test_oal_rejects_invalid_date_literal() -> None:
    loaded = load_from_text(
        '{"package":"typed","classes":[{"name":"Record","attributes":[{"name":"createdOn","type":"date"}]}]}'
    )
    assert loaded.ok and loaded.model is not None
    record = loaded.model.get_class("Record")
    assert record is not None

    result = translate_action(
        loaded.model,
        ['self.createdOn = date("2026-02-30");'],
        cls=record,
    )

    assert len(result.todos) == 1
    assert "tanggal ISO valid" in result.todos[0]


def test_oal_timestamp_literal_and_comparison() -> None:
    loaded = load_from_text(
        '{"package":"typed","classes":[{"name":"Record","attributes":'
        '[{"name":"createdAt","type":"timestamp"},{"name":"updatedAt","type":"timestamp"}]}]}'
    )
    assert loaded.ok and loaded.model is not None
    record = loaded.model.get_class("Record")
    assert record is not None

    result = translate_action(
        loaded.model,
        [
            'self.createdAt = timestamp("2026-12-20T02:35:00Z");',
            "isRecent = self.createdAt < self.updatedAt;",
        ],
        cls=record,
    )

    assert result.todos == []
    code = "\n".join(result.lines)
    assert 'this.setCreatedAt(Instant.parse("2026-12-20T02:35:00Z"));' in code
    assert "boolean isRecent = (this.getCreatedAt().compareTo(this.getUpdatedAt()) < 0);" in code


def test_oal_rejects_timestamp_without_timezone() -> None:
    loaded = load_from_text(
        '{"package":"typed","classes":[{"name":"Record","attributes":[{"name":"createdAt","type":"timestamp"}]}]}'
    )
    assert loaded.ok and loaded.model is not None
    record = loaded.model.get_class("Record")
    assert record is not None

    result = translate_action(
        loaded.model,
        ['self.createdAt = timestamp("2026-12-20T02:35:00");'],
        cls=record,
    )

    assert len(result.todos) == 1
    assert "timestamp ISO-8601 dengan zona waktu" in result.todos[0]


def test_oal_inline_statements_loop_control_and_invoke() -> None:
    model = _load_ecommers_model()
    order = model.get_class("Order")
    assert order is not None

    res = translate_action(
        model,
        [
            "select many products from instances of Product;",
            "remaining = 2; remaining = remaining + 1;",
            "while (remaining > 0)",
            "if (remaining == 1)",
            "continue;",
            "end if;",
            "remaining = remaining - 1; break;",
            "end while;",
            "invoke self.computeTotal();",
        ],
        cls=order,
        kind="operation",
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "int remaining = 2;" in code
    assert "while ((remaining > 0)) {" in code
    assert "continue;" in code
    assert "break;" in code
    assert "this.computeTotal();" in code


def test_oal_statement_lexer_preserves_string_semicolons_and_not_call_syntax() -> None:
    model = _load_ecommers_model()
    gate_cls = model.get_class("Order")
    assert gate_cls is not None

    res = translate_action(
        model,
        ['self.orderNo = "G-1;A";', "if not(true)", "end if;"],
        cls=gate_cls,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert 'this.setOrderNo("G-1;A");' in code
    assert "if ((!Ops.bool(true))) {" in code


def test_oal_named_operation_arguments_and_boolean_condition_validation() -> None:
    loaded = load_from_text(
        '{"package":"oalargs","classes":[{"name":"Worker","operations":[{"name":"setValue",'
        '"params":[{"name":"value","type":"integer"}],"body":[]}]}]}'
    )
    assert loaded.ok and loaded.model is not None
    model = loaded.model
    worker = model.get_class("Worker")
    assert worker is not None

    res = translate_action(
        model,
        [
            "self.setValue(value: value);",
            "if (1)",
            "  self.setValue(value);",
            "end if;",
        ],
        cls=worker,
        params={"value": INTEGER},
        kind="operation",
    )

    assert "this.setValue(value);" in "\n".join(res.lines)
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
    model = _load_ecommers_model()
    order = model.get_class("Order")
    assert order is not None

    res = translate_action(model, ['self.daysSinceDelivery = "yes";'], cls=order)

    assert len(res.todos) == 1
    assert "Tipe nilai tidak cocok dengan atribut 'daysSinceDelivery'" in res.todos[0]

def test_oal_unknown_statement_falls_back_to_todo_comment() -> None:
    """Baris OAL yang tidak dikenali menghasilkan komentar // TODO tanpa memicu crash."""
    model = _load_ecommers_model()
    product = model.get_class("Product")
    assert product is not None

    oal = [
        'self.name = "Central";',
        "invoke magic_unsupported_syntax(123);",
        "self.stock = 100;",
    ]
    res = translate_action(model, oal, cls=product, kind="operation", indent=2)

    assert len(res.todos) == 1
    assert "invoke magic_unsupported_syntax(123);" in res.todos[0]
    code = "\n".join(res.lines)
    assert 'this.setName("Central");' in code
    assert "// TODO: invoke magic_unsupported_syntax(123);" in code
    assert "this.setStock(100);" in code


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


def test_official_oal_reserved_word_set_contains_52_keywords() -> None:
    assert len(OAL_KEYWORDS) == 52


def test_assign_attribute_and_expression_keywords_are_case_insensitive() -> None:
    model = _minimal_oal_model()
    worker = model.get_class("Worker")
    assert worker is not None
    worker.attributes.append(Attribute("value", INTEGER))
    worker.operations.append(Operation(name="copy", params=[Parameter("amount", INTEGER)]))

    res = translate_action(
        model,
        ["ASSIGN SELF.value = PARAM.amount;"],
        cls=worker,
        params={"amount": INTEGER},
    )

    assert res.todos == []
    assert "this.setValue(amount);" in "\n".join(res.lines)


def test_relationship_phrase_is_translated_for_navigation() -> None:
    model = _minimal_oal_model()
    model.relationships.append(
        Relationship(
            rel_id="R1",
            kind="binary",
            ends=[
                RelEnd("Worker", Multiplicity(0, None), "owns"),
                RelEnd("Item", Multiplicity(0, None), "is owned by"),
            ],
        )
    )
    worker = model.get_class("Worker")
    assert worker is not None

    res = translate_action(
        model,
        [
            "create object instance item of Item;",
            "relate self to item across R1.'owns';",
            "select one other related by self->Item[R1.'owns'];",
            "unrelate self from item across R1.'owns';",
        ],
        cls=worker,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert 'Relationships.relate("R1", this, item, "owns");' in code
    assert 'Relationships.navigate(this, "R1", Item.class, "owns")' in code
    assert 'Relationships.unrelate("R1", this, item, "owns");' in code


def test_bridge_and_transform_calls_use_declared_java_mappings() -> None:
    model_data = {
        "package": "oalcalls",
        "classes": [
            {
                "name": "Worker",
                "operations": [{
                    "name": "absolute",
                    "params": [{"name": "value", "type": "integer"}],
                    "return_type": "integer",
                    "body": [
                        "raw = bridge MathOps::abs(param.value);",
                        "normalized = transform Worker::normalize(raw);",
                        "return normalized;",
                    ],
                }],
            }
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
            "class_name": "Worker",
            "name": "normalize",
            "java_class": "java.lang.Math",
            "java_method": "abs",
            "params": [{"name": "value", "type": "integer"}],
            "return_type": "integer",
        }],
    }
    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None
    worker = loaded.model.get_class("Worker")
    assert worker is not None

    res = translate_action(
        loaded.model,
        worker.operations[0].body,
        cls=worker,
        params={param.name: param.type for param in worker.operations[0].params},
        return_type=worker.operations[0].return_type,
    )

    assert res.todos == []
    code = "\n".join(res.lines)
    assert "int raw = java.lang.Math.abs(value);" in code
    assert "int normalized = java.lang.Math.abs(raw);" in code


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


def test_oal_class_event_target_must_match_event_owner() -> None:
    model_data = {
        "package": "classeventvalidation",
        "classes": [
            {
                "name": "Owner",
                "key_letters": "OWN",
                "state_machine": {
                    "scope": "class",
                    "initial": "Waiting",
                    "states": ["Waiting"],
                    "events": [{"name": "Changed"}],
                    "transitions": [],
                },
            },
            {
                "name": "Other",
                "key_letters": "OTH",
                "state_machine": {
                    "scope": "class",
                    "initial": "Waiting",
                    "states": ["Waiting"],
                    "events": [{"name": "Changed"}],
                    "transitions": [],
                },
            },
        ],
    }
    loaded = load_from_text(json.dumps(model_data))
    assert loaded.ok and loaded.model is not None
    other = loaded.model.get_class("Other")
    assert other is not None

    result = translate_action(
        loaded.model,
        ["generate OWN:Changed() to OTH class;"],
        cls=other,
    )

    assert len(result.todos) == 1
    assert "sesuai dengan kelas deklarasi event" in result.todos[0]
