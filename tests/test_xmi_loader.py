"""Tests for importing UML 2.x XMI class models."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from xtuml_java.generator.emitter import generate_project
from xtuml_java.generator.emitter import write_project
from xtuml_java.loader.json_loader import load_from_file, load_from_text


SAMPLE_XMI = '''<?xml version="1.0" encoding="UTF-8"?>
<xmi:XMI xmlns:xmi="http://www.omg.org/spec/XMI/20131001"
         xmlns:uml="http://www.eclipse.org/uml2/5.0.0/UML" xmi:version="2.5">
  <uml:Model xmi:id="model1" name="ShopModel">
    <packagedElement xmi:type="uml:PrimitiveType" xmi:id="stringType" name="String"/>
    <packagedElement xmi:type="uml:PrimitiveType" xmi:id="intType" name="Integer"/>
    <packagedElement xmi:type="uml:PrimitiveType" xmi:id="realType" name="Real"/>
    <packagedElement xmi:type="uml:PrimitiveType" xmi:id="dateType" name="Date"/>
    <packagedElement xmi:type="uml:PrimitiveType" xmi:id="dateTimeType" name="DateTime"/>
    <packagedElement xmi:type="uml:Enumeration" xmi:id="enum1" name="OrderStatus">
      <ownedLiteral xmi:type="uml:EnumerationLiteral" xmi:id="lit1" name="NEW"/>
      <ownedLiteral xmi:type="uml:EnumerationLiteral" xmi:id="lit2" name="PAID"/>
    </packagedElement>
    <packagedElement xmi:type="uml:Class" xmi:id="customer" name="Customer">
      <ownedAttribute xmi:type="uml:Property" xmi:id="customerName" name="name" type="stringType"/>
    </packagedElement>
    <packagedElement xmi:type="uml:Class" xmi:id="order" name="Order">
      <ownedAttribute xmi:type="uml:Property" xmi:id="orderId" name="orderId" type="stringType"/>
      <ownedAttribute xmi:type="uml:Property" xmi:id="orderStatus" name="status" type="enum1"/>
      <ownedAttribute xmi:type="uml:Property" xmi:id="orderAmount" name="amount" type="realType"/>
      <ownedAttribute xmi:type="uml:Property" xmi:id="orderDate" name="createdOn" type="dateType"/>
      <ownedAttribute xmi:type="uml:Property" xmi:id="orderDateTime" name="createdAt" type="dateTimeType"/>
      <ownedOperation xmi:type="uml:Operation" xmi:id="pay" name="pay">
        <ownedParameter xmi:type="uml:Parameter" xmi:id="amount" name="amount" type="intType" direction="in"/>
        <ownedParameter xmi:type="uml:Parameter" xmi:id="result" name="result" type="stringType" direction="return"/>
      </ownedOperation>
      <generalization xmi:type="uml:Generalization" xmi:id="gen1" general="customer"/>
    </packagedElement>
    <packagedElement xmi:type="uml:Association" xmi:id="assoc1" name="customerOrders" memberEnd="endCustomer endOrder">
      <ownedEnd xmi:type="uml:Property" xmi:id="endCustomer" name="customer" type="customer">
        <lowerValue xmi:type="uml:LiteralInteger" value="1"/><upperValue xmi:type="uml:LiteralInteger" value="1"/>
      </ownedEnd>
      <ownedEnd xmi:type="uml:Property" xmi:id="endOrder" name="orders" type="order">
        <lowerValue xmi:type="uml:LiteralInteger" value="0"/><upperValue xmi:type="uml:LiteralUnlimitedNatural" value="-1"/>
      </ownedEnd>
    </packagedElement>
  </uml:Model>
</xmi:XMI>'''


def test_import_xmi_class_model_into_project_ir() -> None:
    result = load_from_text(SAMPLE_XMI)

    assert result.ok and result.model is not None
    model = result.model
    assert model.package == "shopmodel"
    assert [(enum.name, enum.values) for enum in model.enums] == [("OrderStatus", ["NEW", "PAID"])]

    order = model.get_class("Order")
    assert order is not None
    assert [(attribute.name, str(attribute.type)) for attribute in order.attributes] == [
        ("orderId", "string"), ("status", "enum:OrderStatus"),
        ("amount", "real"), ("createdOn", "date"), ("createdAt", "timestamp")
    ]
    assert order.operations[0].params[0].name == "amount"
    assert order.operations[0].return_type.kind == "string"
    assert any("body belum tersedia" in warning.message for warning in result.errors)
    assert model.supertype_of(order) == model.get_class("Customer")

    assert len(model.relationships) == 2
    association = next(rel for rel in model.relationships if rel.kind == "binary")
    assert [str(end.multiplicity) for end in association.ends] == ["1", "0..*"]
    generated = generate_project(model)
    assert "enum OrderStatus" in generated.files["Main.java"]
    assert "class Order" in generated.files["Main.java"]
    assert "Relationships.defineBinary" in generated.files["Main.java"]


def test_invalid_xmi_returns_loader_error() -> None:
    result = load_from_text("<xmi:XMI>")
    assert not result.ok
    assert result.errors
    assert "XML tidak valid" in result.errors[0].message


def test_load_xmi_file_dispatches_by_content(tmp_path: Path) -> None:
    xmi_path = tmp_path / "shop.xmi"
    xmi_path.write_text(SAMPLE_XMI, encoding="utf-8")
    result = load_from_file(xmi_path)
    assert result.ok and result.model is not None
    assert result.model.get_class("Order") is not None


@pytest.mark.skipif(shutil.which("javac") is None, reason="JDK (javac) tidak tersedia di PATH")
def test_imported_xmi_generates_compilable_java(tmp_path: Path) -> None:
    result = load_from_text(SAMPLE_XMI)
    assert result.ok and result.model is not None

    written = write_project(generate_project(result.model), tmp_path / "out")
    compile_result = subprocess.run(["javac", *[str(path) for path in written]], capture_output=True, text=True)
    assert compile_result.returncode == 0, compile_result.stderr
