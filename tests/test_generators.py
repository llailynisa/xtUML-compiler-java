"""Tes generator: enum, class, relasi, state machine, emitter (single-file output)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import dataclasses
import tempfile
import unittest

from xtuml_java.generator.emitter import RUNTIME_FILES, generate_project, write_project
from xtuml_java.loader.json_loader import load_from_text, load_model

MODEL = load_model(ROOT / "models" / "ecommers_schema.json")
PROJECT = generate_project(MODEL)
F = PROJECT.files
MAIN_CODE = F["Main.java"]


class Generators(unittest.TestCase):
    def test_file_set(self):
        self.assertEqual(set(F), {"Main.java"})
        self.assertEqual(PROJECT.todos, [])

    def test_single_public_class_and_package(self):
        self.assertTrue(MAIN_CODE.startswith("package shop;"))
        self.assertEqual(MAIN_CODE.count("package shop;"), 1)
        # Hanya boleh ada 1 top-level public class (Main)
        top_level_publics = [
            line for line in MAIN_CODE.splitlines()
            if line.startswith("public ")
        ]
        self.assertEqual(top_level_publics, ["public class Main {"])

    def test_enum(self):
        self.assertIn("enum PaymentMethod {\n    CARD,\n    BANK_TRANSFER;\n}", MAIN_CODE)
        self.assertIn("enum ProductCategory {\n    ELECTRONICS,\n    FASHION,\n    FOOD;\n}", MAIN_CODE)

    def test_class_structure(self):
        self.assertIn("class Product extends XtumlObject", MAIN_CODE)
        self.assertIn("private ProductCategory category = null;", MAIN_CODE)
        self.assertIn("public ProductCategory getCategory()", MAIN_CODE)
        self.assertIn("public void setCategory(ProductCategory value)", MAIN_CODE)
        self.assertIn('return "PROD";', MAIN_CODE)

    def test_java_util_imports_only_when_used(self):
        # Cek apakah import berada di bagian atas file (deduplicated)
        res = load_from_text(
            '{"package":"p","classes":['
            '{"name":"A","attributes":[{"name":"items","type":"inst_ref_set:B"}]},'
            '{"name":"B"}]}'
        )
        self.assertTrue(res.ok)
        code = generate_project(res.model).files["Main.java"]
        self.assertEqual(code.count("import java.util.List;"), 1)
        self.assertEqual(code.count("import java.util.ArrayList;"), 1)

    def test_real_date_and_timestamp_java_types_and_imports(self):
        res = load_from_text(
            '{"package":"p","classes":[{"name":"A","attributes":'
            '[{"name":"amount","type":"real"},{"name":"createdOn","type":"date"},'
            '{"name":"createdAt","type":"timestamp"}]}]}'
        )
        self.assertTrue(res.ok)
        code = generate_project(res.model).files["Main.java"]
        self.assertIn("import java.time.LocalDate;", code)
        self.assertIn("import java.time.Instant;", code)
        self.assertIn("private double amount = 0.0;", code)
        self.assertIn("private LocalDate createdOn = null;", code)
        self.assertIn("private Instant createdAt = null;", code)

    def test_generalization(self):
        self.assertIn("abstract class Payment extends XtumlObject", MAIN_CODE)
        self.assertIn("public abstract boolean validate();", MAIN_CODE)
        self.assertIn("class CardPayment extends Payment", MAIN_CODE)
        self.assertIn("@Override\n    public boolean validate()", MAIN_CODE)

    def test_model_setup_registers_relations_with_multiplicity(self):
        self.assertIn('Relationships.defineBinary("R1", Customer.class, "1", "places", Order.class, "0..*", "is placed by");', MAIN_CODE)
        self.assertIn('"R2", Order.class, "1", "is paid by", Payment.class, "1", "pays for"', MAIN_CODE)
        self.assertIn('Relationships.defineAssociative("R3", Order.class, "0..*"', MAIN_CODE)
        self.assertIn("OrderLine.class);", MAIN_CODE)
        self.assertIn('Relationships.defineGeneralization("R5", Payment.class, CardPayment.class, BankTransfer.class);', MAIN_CODE)

    def test_state_machine_members(self):
        for needle in (
            "public enum State {",
            'NEW("New"),',
            "protected State currentState = State.NEW;",
            "public void dispatch(Event event)",
            "private void enter(State next, Event rcvd_evt)",
            "private void action_Paid(Event rcvd_evt)",
            'event.getName().equals("Pay")',
        ):
            self.assertIn(needle, MAIN_CODE)

        # Pastikan CardPayment mewarisi dispatch dari Payment.
        card_payment_section = MAIN_CODE.split("class CardPayment extends Payment")[1].split("class BankTransfer extends Payment")[0]
        self.assertNotIn("dispatch", card_payment_section)

    def test_runtime_included_without_old_package(self):
        for class_decl in (
            "abstract class XtumlObject",
            "final class Event",
            "final class Runtime",
            "final class Store",
            "final class Relationships",
            "final class Multiplicity",
            "class CardinalityViolationException",
            "final class Ops",
        ):
            self.assertIn(class_decl, MAIN_CODE)
        self.assertNotIn("xtuml.runtime", MAIN_CODE)
        self.assertNotIn("xtuml_java.generator.runtime", MAIN_CODE)
    def test_main_contains_scenario_and_violation_handler(self):
        self.assertIn("ModelSetup.init();", MAIN_CODE)
        self.assertIn("catch (CardinalityViolationException ex)", MAIN_CODE)
        self.assertIn("Runtime.run();", MAIN_CODE)

    def test_generation_is_in_memory_until_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = generate_project(MODEL)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            written = write_project(proj, tmp)
            self.assertEqual(len(written), 1)
            self.assertTrue((Path(tmp) / "shop" / "Main.java").exists())

    def test_nested_package_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = generate_project(dataclasses.replace(MODEL, package="com.kampus.parkir"))
            written = write_project(proj, tmp)
            self.assertEqual(len(written), 1)
            self.assertTrue((Path(tmp) / "com" / "kampus" / "parkir" / "Main.java").exists())

    def test_java_keyword_attribute_is_escaped(self):
        res = load_from_text('{"package":"p","classes":[{"name":"A","attributes":[{"name":"default","type":"integer"}]}]}')
        code = generate_project(res.model).files["Main.java"]
        self.assertIn("private int default_ = 0;", code)
        self.assertIn("public int getDefault()", code)

    def test_attribute_clashing_with_object_methods_is_rejected(self):
        for name in ("class", "instanceId", "keyLetters", "currentState"):
            res = load_from_text('{"package":"p","classes":[{"name":"A","attributes":[{"name":"%s","type":"integer"}]}]}' % name)
            self.assertFalse(res.ok, name)

    def test_operation_clashing_with_builtin_is_rejected(self):
        for name in ("dispatch", "toString", "hashCode", "enter"):
            res = load_from_text('{"package":"p","classes":[{"name":"A","operations":[{"name":"%s"}]}]}' % name)
            self.assertFalse(res.ok, name)


if __name__ == "__main__":
    unittest.main()