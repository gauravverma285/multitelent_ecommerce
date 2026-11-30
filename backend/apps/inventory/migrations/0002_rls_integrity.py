"""RLS on every inventory table, cross-tenant reference triggers, batch/variant consistency,
and an append-only stock ledger (movements can never be updated or deleted)."""

from django.db import migrations

from core.db.rls import EnableTenantRLS

V = ("variant_id", "catalog_product_variant")
LOC = ("location_id", "inventory_location")
B = ("batch_id", "inventory_batch")

REFERENCES = [
    ("inventory_item", [V]),
    ("inventory_batch", [V]),
    ("inventory_stock_level", [V, LOC, B]),
    ("inventory_reorder_rule", [V, LOC]),
    ("inventory_stock_movement", [V, LOC, B]),
    ("inventory_reservation", [V, LOC, B]),
    ("inventory_supplier_item", [("supplier_id", "inventory_supplier"), V]),
    ("inventory_purchase_order", [("supplier_id", "inventory_supplier"), LOC]),
    ("inventory_purchase_order_line", [("purchase_order_id", "inventory_purchase_order"), V]),
    ("inventory_goods_receipt", [("purchase_order_id", "inventory_purchase_order"), LOC]),
    ("inventory_goods_receipt_line", [("receipt_id", "inventory_goods_receipt"),
                                      ("po_line_id", "inventory_purchase_order_line"), B]),
    ("inventory_transfer", [("from_location_id", "inventory_location"),
                            ("to_location_id", "inventory_location")]),
    ("inventory_transfer_line", [("transfer_id", "inventory_transfer"), V, B]),
    ("inventory_stock_count", [LOC]),
    ("inventory_stock_count_line", [("count_id", "inventory_stock_count"), V, B]),
]
BATCHED = [
    "inventory_stock_level", "inventory_stock_movement", "inventory_reservation",
    "inventory_transfer_line", "inventory_stock_count_line",
]

FUNCTIONS = r"""
CREATE OR REPLACE FUNCTION inventory_batch_matches_variant() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b_variant uuid;
BEGIN
  IF NEW.batch_id IS NOT NULL THEN
    SELECT variant_id INTO b_variant FROM inventory_batch WHERE id = NEW.batch_id;
    IF b_variant IS DISTINCT FROM NEW.variant_id THEN
      RAISE EXCEPTION 'inventory: batch belongs to another product variant' USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION inventory_ledger_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'inventory: stock movements are append-only' USING ERRCODE = '23514';
END $$;

CREATE TRIGGER inventory_stock_movement_append_only
  BEFORE UPDATE OR DELETE ON inventory_stock_movement
  FOR EACH ROW EXECUTE FUNCTION inventory_ledger_append_only();
"""


def _forward() -> str:
    sql = [FUNCTIONS]
    for table, refs in REFERENCES:
        args = ", ".join(f"'{c}', '{t}'" for c, t in refs)
        sql.append(
            f"CREATE TRIGGER {table}_same_tenant BEFORE INSERT OR UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant({args});"
        )
    for table in BATCHED:
        sql.append(
            f"CREATE TRIGGER {table}_batch_variant BEFORE INSERT OR UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION inventory_batch_matches_variant();"
        )
    return "\n".join(sql)


def _reverse() -> str:
    sql = [f"DROP TRIGGER IF EXISTS {t}_same_tenant ON {t};" for t, _ in REFERENCES]
    sql += [f"DROP TRIGGER IF EXISTS {t}_batch_variant ON {t};" for t in BATCHED]
    sql += [
        "DROP TRIGGER IF EXISTS inventory_stock_movement_append_only ON inventory_stock_movement;",
        "DROP FUNCTION IF EXISTS inventory_ledger_append_only();",
        "DROP FUNCTION IF EXISTS inventory_batch_matches_variant();",
    ]
    return "\n".join(sql)


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0001_initial"),
        ("catalog", "0002_rls_integrity"),  # provides catalog_same_tenant()
        ("core", "0001_rls_functions"),
    ]

    operations = [
        *(
            EnableTenantRLS(name)
            for name in (
                "location", "stocksettings", "inventoryitem", "batch", "stocklevel",
                "reorderrule", "stockmovement", "reservation", "supplier", "supplieritem",
                "documentcounter", "purchaseorder", "purchaseorderline", "goodsreceipt",
                "goodsreceiptline", "transfer", "transferline", "stockcount", "stockcountline",
            )
        ),
        migrations.RunSQL(_forward(), _reverse()),
    ]
