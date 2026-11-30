"""RLS on every catalog table, plus integrity triggers.

RLS hides other tenants' rows, but a foreign key to another tenant's row could still be written
by code running with RLS bypassed. These BEFORE triggers make the database itself refuse any
reference that crosses tenants, and refuse category cycles.
"""

from django.db import migrations

from core.db.rls import EnableTenantRLS

SAME_TENANT = r"""
CREATE OR REPLACE FUNCTION catalog_same_tenant() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  i int; col text; tbl text; ref uuid; ref_tenant uuid; found boolean;
BEGIN
  FOR i IN 0 .. (TG_NARGS / 2 - 1) LOOP
    col := TG_ARGV[i * 2];
    tbl := TG_ARGV[i * 2 + 1];
    EXECUTE format('SELECT ($1).%I', col) USING NEW INTO ref;
    IF ref IS NOT NULL THEN
      found := false;
      EXECUTE format('SELECT tenant_id, true FROM %I WHERE id = $1', tbl)
        USING ref INTO ref_tenant, found;
      IF NOT coalesce(found, false) OR ref_tenant IS DISTINCT FROM NEW.tenant_id THEN
        RAISE EXCEPTION 'catalog: %.% must reference a row of the same tenant', TG_TABLE_NAME, col
          USING ERRCODE = '23514';
      END IF;
    END IF;
  END LOOP;
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION catalog_category_no_cycle() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_path text;
BEGIN
  IF NEW.parent_id IS NOT NULL THEN
    SELECT path INTO parent_path FROM catalog_category WHERE id = NEW.parent_id;
    IF parent_path IS NOT NULL
       AND position(replace(NEW.id::text, '-', '') || '/' IN parent_path) > 0 THEN
      RAISE EXCEPTION 'catalog: category cannot be its own ancestor' USING ERRCODE = '23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER catalog_category_no_cycle BEFORE INSERT OR UPDATE OF parent_id ON catalog_category
  FOR EACH ROW EXECUTE FUNCTION catalog_category_no_cycle();
"""

# (table, [(column, referenced table), ...])
REFERENCES = [
    ("catalog_category", [("parent_id", "catalog_category"), ("image_id", "builder_media_asset")]),
    ("catalog_attribute_option", [("attribute_id", "catalog_attribute")]),
    ("catalog_category_attribute", [("category_id", "catalog_category"),
                                    ("attribute_id", "catalog_attribute")]),
    ("catalog_product", [("primary_category_id", "catalog_category")]),
    ("catalog_product_category", [("product_id", "catalog_product"),
                                  ("category_id", "catalog_category")]),
    ("catalog_product_variant", [("product_id", "catalog_product")]),
    ("catalog_product_media", [("product_id", "catalog_product"),
                               ("variant_id", "catalog_product_variant"),
                               ("asset_id", "builder_media_asset")]),
    ("catalog_bundle_item", [("bundle_id", "catalog_product"),
                             ("variant_id", "catalog_product_variant")]),
    ("catalog_customization_field", [("product_id", "catalog_product")]),
    ("catalog_product_file", [("product_id", "catalog_product")]),
]


def _triggers() -> str:
    sql = [SAME_TENANT]
    for table, refs in REFERENCES:
        args = ", ".join(f"'{c}', '{t}'" for c, t in refs)
        sql.append(
            f"CREATE TRIGGER {table}_same_tenant BEFORE INSERT OR UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant({args});"
        )
    return "\n".join(sql)


def _drop() -> str:
    sql = [f"DROP TRIGGER IF EXISTS {t}_same_tenant ON {t};" for t, _ in REFERENCES]
    sql += [
        "DROP TRIGGER IF EXISTS catalog_category_no_cycle ON catalog_category;",
        "DROP FUNCTION IF EXISTS catalog_category_no_cycle();",
        "DROP FUNCTION IF EXISTS catalog_same_tenant();",
    ]
    return "\n".join(sql)


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0001_initial"),
        ("builder", "0002_rls"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        *(
            EnableTenantRLS(name)
            for name in (
                "category", "attribute", "attributeoption", "categoryattribute", "document",
                "product", "productcategory", "productvariant", "productmedia", "bundleitem",
                "customizationfield", "productfile",
            )
        ),
        migrations.RunSQL(_triggers(), _drop()),
    ]
