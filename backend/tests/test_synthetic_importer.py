import copy
import unittest
from contextlib import AbstractContextManager
from pathlib import Path
from unittest.mock import patch

from synthetic_data.import_operational_dataset import (
    CSV_COLUMNS,
    ImportValidationError,
    assess_collisions,
    load_csv_files,
    parse_args,
    validate_dataset,
)


DATA_DIR = (
    Path(__file__).resolve().parents[1]
    / "generated"
    / "synthetic_operational_v1_seed_20261210"
)


class _DryRunConnection:
    def __init__(self):
        self.statements = []

    def exec_driver_sql(self, statement):
        self.statements.append(statement)
        return self


class _ConnectionContext(AbstractContextManager):
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _ExecutionContext:
    def __init__(self, connection):
        self.connection = connection

    def execution_options(self, **kwargs):
        return _ConnectionContext(self.connection)


class _BeginContext(AbstractContextManager):
    def __init__(self, connection, on_rollback=None):
        self.connection = connection
        self.on_rollback = on_rollback

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is not None and self.on_rollback is not None:
            self.on_rollback()
        return False


class SyntheticImporterTests(unittest.TestCase):
    def setUp(self):
        self.csv_data = load_csv_files(DATA_DIR)
        self.generated = validate_dataset(copy.deepcopy(self.csv_data))

    def test_cli_defaults_to_dry_run(self):
        args = parse_args([])
        self.assertFalse(args.apply)

    def test_cli_accepts_explicit_apply(self):
        args = parse_args(["--apply"])
        self.assertTrue(args.apply)

    def test_real_generated_dataset_passes_validation(self):
        self.assertEqual(len(self.generated["orders"]), 5000)
        self.assertEqual(len(self.generated["deliveries"]), 5000)
        self.assertEqual(len(self.generated["pick_pack_tasks"]), 10000)
        self.assertEqual(len(self.generated["exceptions"]), 499)
        self.assertEqual(set(CSV_COLUMNS), set(self.csv_data))

    def test_wrong_database_name_is_rejected(self):
        from synthetic_data import import_operational_dataset as importer

        with patch.object(
            importer.settings,
            "DATABASE_URL",
            "postgresql+psycopg://postgres:password@localhost:5432/macroops",
        ):
            with self.assertRaises(ImportValidationError):
                importer.validate_database_name()

    def test_dry_run_executes_no_writes_or_ddl(self):
        from synthetic_data import import_operational_dataset as importer

        connection = _DryRunConnection()
        existing = {
            table: [] for table in CSV_COLUMNS
        }
        with (
            patch.object(importer, "validate_database_name"),
            patch.object(importer, "load_csv_files", return_value=self.csv_data),
            patch.object(importer, "validate_dataset", return_value=self.generated),
            patch.object(importer, "verify_database_connection"),
            patch.object(importer, "_fetch_existing", return_value=existing),
            patch.object(importer.engine, "connect", return_value=_ExecutionContext(connection)),
        ):
            report = importer.run_import(DATA_DIR, apply=False)

        forbidden = ("insert ", "update ", "delete ", "truncate ", "create ",
                     "alter ", "drop ")
        statements = [statement.lower() for statement in connection.statements]
        self.assertFalse(any(
            statement.strip().startswith(forbidden)
            for statement in statements
        ))
        self.assertFalse(report["writes_performed"])
        self.assertEqual(report["mode"], "dry-run")

    def test_duplicate_delivery_for_order_is_rejected(self):
        duplicate = copy.deepcopy(self.generated["deliveries"][0])
        duplicate["id"] = "00000000-0000-0000-0000-000000000001"
        generated = copy.deepcopy(self.generated)
        generated["deliveries"].append(duplicate)
        csv_data = {
            table: [
                {
                    key: str(value) if not isinstance(value, str) else value
                    for key, value in row.items()
                }
                for row in rows
            ]
            for table, rows in generated.items()
        }
        with self.assertRaises(ImportValidationError):
            validate_dataset(csv_data)

    def test_pk_collisions_across_all_nine_tables_reject(self):
        existing = copy.deepcopy(self.generated)
        for table in CSV_COLUMNS:
            existing[table] = copy.deepcopy(existing[table][:1])
            if table in existing and existing[table]:
                existing_row = existing[table][0]
                for field in CSV_COLUMNS[table]:
                    if field not in {"id", "warehouse_id", "product_id",
                                     "order_id", "delivery_id",
                                     "delivery_partner_id"}:
                        existing_row[field] = "__DIFFERENT__"

        conflicts, partial, classification = assess_collisions(
            self.generated, existing
        )
        self.assertEqual(classification, "PARTIAL_OR_CONFLICTING")
        self.assertTrue(conflicts)
        self.assertTrue(partial)

    def test_natural_key_collision_rejected_independently_of_pk(self):
        existing = copy.deepcopy(self.generated)
        existing["orders"] = [copy.deepcopy(existing["orders"][0])]
        existing["orders"][0]["id"] = "ffffffff-ffff-ffff-ffff-ffffffffffff"

        conflicts, partial, classification = assess_collisions(
            {"orders": [copy.deepcopy(self.generated["orders"][0])]},
            {"orders": existing["orders"]},
        )
        self.assertEqual(classification, "PARTIAL_OR_CONFLICTING")
        self.assertTrue(conflicts)
        self.assertTrue(partial)

    def test_exact_full_dataset_rerun_is_complete_match_no_op(self):
        existing = copy.deepcopy(self.generated)
        conflicts, partial, classification = assess_collisions(
            self.generated, existing
        )
        self.assertEqual(conflicts, [])
        self.assertEqual(partial, [])
        self.assertEqual(classification, "COMPLETE_MATCH")

    def test_same_ids_with_different_values_rejected(self):
        existing = copy.deepcopy(self.generated)
        existing["orders"][0]["order_status"] = "__DIFFERENT__"
        conflicts, partial, classification = assess_collisions(
            {"orders": [copy.deepcopy(self.generated["orders"][0])]},
            {"orders": [copy.deepcopy(existing["orders"][0])]},
        )
        self.assertEqual(classification, "PARTIAL_OR_CONFLICTING")
        self.assertTrue(conflicts)
        self.assertTrue(partial)

    def test_partial_import_rejected(self):
        existing = copy.deepcopy(self.generated)
        existing["orders"] = [copy.deepcopy(existing["orders"][0])]
        conflicts, partial, classification = assess_collisions(
            self.generated, existing
        )
        self.assertEqual(classification, "PARTIAL_OR_CONFLICTING")
        self.assertTrue(partial)

    def test_exception_delivery_must_belong_to_exception_order(self):
        csv_data = copy.deepcopy(self.csv_data)
        exception = csv_data["exceptions"][0]
        exception_delivery = next(
            row for row in csv_data["deliveries"]
            if row["order_id"] != exception["order_id"]
        )
        exception["delivery_id"] = exception_delivery["id"]
        with self.assertRaises(ImportValidationError):
            validate_dataset(csv_data)

    def test_final_table_failure_rolls_back_all_insertions(self):
        from synthetic_data import import_operational_dataset as importer

        rollback_calls = []
        connection = object()

        with (
            patch.object(importer, "validate_database_name"),
            patch.object(importer, "load_csv_files", return_value=self.csv_data),
            patch.object(importer, "validate_dataset", return_value=self.generated),
            patch.object(importer, "verify_database_connection"),
            patch.object(
                importer,
                "_fetch_existing",
                return_value={table: [] for table in CSV_COLUMNS},
            ),
            patch.object(
                importer.engine,
                "begin",
                return_value=_BeginContext(
                    connection,
                    on_rollback=lambda: rollback_calls.append(True),
                ),
            ),
            patch.object(
                importer,
                "insert_dataset",
                side_effect=RuntimeError("failure in exceptions insert"),
            ),
        ):
            with self.assertRaises(RuntimeError):
                importer.run_import(DATA_DIR, apply=True)

        self.assertEqual(rollback_calls, [True])

    def test_complete_rerun_does_not_call_insert_and_preserves_records(self):
        from synthetic_data import import_operational_dataset as importer

        existing = copy.deepcopy(self.generated)
        connection = object()
        with (
            patch.object(importer, "validate_database_name"),
            patch.object(importer, "load_csv_files", return_value=self.csv_data),
            patch.object(importer, "validate_dataset", return_value=self.generated),
            patch.object(importer, "verify_database_connection"),
            patch.object(importer, "_fetch_existing", return_value=existing),
            patch.object(
                importer.engine,
                "begin",
                return_value=_BeginContext(connection),
            ),
            patch.object(importer, "insert_dataset") as insert,
        ):
            report = importer.run_import(DATA_DIR, apply=True)

        insert.assert_not_called()
        self.assertFalse(report["writes_performed"])
        self.assertEqual(report["result"], "already-imported")


if __name__ == "__main__":
    unittest.main()
