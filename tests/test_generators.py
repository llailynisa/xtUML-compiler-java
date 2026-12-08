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

MODEL = load_model(ROOT / "models" / "parking_gate.json")
PROJECT = generate_project(MODEL)
F = PROJECT.files
MAIN_CODE = F["Main.java"]


class Generators(unittest.TestCase):
    def test_file_set(self):
        self.assertEqual(set(F), {"Main.java"})
        self.assertEqual(PROJECT.todos, [])

    def test_single_public_class_and_package(self):
        self.assertTrue(MAIN_CODE.startswith("package parking;"))
        self.assertEqual(MAIN_CODE.count("package parking;"), 1)
        # Hanya boleh ada 1 top-level public class (Main)
        top_level_publics = [
            line for line in MAIN_CODE.splitlines()
            if line.startswith("public ")
        ]
        self.assertEqual(top_level_publics, ["public class Main {"])

    def test_enum(self):
        self.assertIn("enum SlotStatus {\n    FREE,\n    OCCUPIED,\n    RESERVED;\n}", MAIN_CODE)

    def test_class_structure(self):
        self.assertIn("class ParkingSlot extends XtumlObject", MAIN_CODE)
        self.assertIn("private SlotStatus status = null;", MAIN_CODE)
        self.assertIn("public SlotStatus getStatus()", MAIN_CODE)
        self.assertIn("public void setStatus(SlotStatus value)", MAIN_CODE)
        self.assertIn('return "SLOT";', MAIN_CODE)

    def test_java_util_imports_only_when_used(self):
        # Di parking_gate, cek apakah import berada di bagian atas file (deduplicated)
        res = load_from_text(
            '{"package":"p","classes":['
            '{"name":"A","attributes":[{"name":"items","type":"inst_ref_set:B"}]},'
            '{"name":"B"}]}'
        )
        self.assertTrue(res.ok)
        code = generate_project(res.model).files["Main.java"]
        self.assertEqual(code.count("import java.util.List;"), 1)
        self.assertEqual(code.count("import java.util.ArrayList;"), 1)

    def test_generalization(self):
        self.assertIn("abstract class Gate extends XtumlObject", MAIN_CODE)
        self.assertIn("public abstract void handleVehicle(Vehicle veh);", MAIN_CODE)
        self.assertIn("class EntryGate extends Gate", MAIN_CODE)
        self.assertIn("@Override\n    public void handleVehicle(Vehicle veh)", MAIN_CODE)

    def test_model_setup_registers_relations_with_multiplicity(self):
        self.assertIn('Relationships.defineBinary("R1", ParkingLot.class, "1", "contains", ParkingSlot.class, "0..*", "is in");', MAIN_CODE)
        self.assertIn('"R2", ParkingLot.class, "1", "operates", Gate.class, "1..*", "operated by"', MAIN_CODE)
        self.assertIn('Relationships.defineAssociative("R4", Vehicle.class, "0..*"', MAIN_CODE)
        self.assertIn("ParkingSession.class);", MAIN_CODE)
        self.assertIn('Relationships.defineGeneralization("R5", Gate.class, EntryGate.class, ExitGate.class);', MAIN_CODE)

    def test_state_machine_members(self):
        for needle in (
            "public enum State {",
            'CLOSED("Closed"),',
            "protected State currentState = State.CLOSED;",
            "public void dispatch(Event event)",
            "private void enter(State next, Event rcvd_evt)",
            "private void action_Opening(Event rcvd_evt)",
            'event.getName().equals("VehicleDetected")',
        ):
            self.assertIn(needle, MAIN_CODE)

        # Pastikan EntryGate tidak mendefinisikan dispatch sendiri (mewarisi dari Gate)
        entry_gate_section = MAIN_CODE.split("class EntryGate extends Gate")[1].split("class ExitGate extends Gate")[0]
        self.assertNotIn("dispatch", entry_gate_section)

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
            self.assertTrue((Path(tmp) / "parking" / "Main.java").exists())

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