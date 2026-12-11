from datetime import date as dt_date
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from fastapi_pagination import Page, paginate
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession

from . import bulk_import
from .dependencies import (
    require_products_configure,
    require_products_create,
    require_products_delete,
    require_products_read,
    require_products_update,
    user_has_permission,
)
from .labels import render_labels_pdf
from .models import ProductType
from .pricelists import (
    create_pricelist,
    create_pricelist_item,
    delete_pricelist,
    delete_pricelist_item,
    get_pricelist,
    list_pricelist_items,
    list_pricelists,
    update_pricelist,
    update_pricelist_item,
)
from .pricing import price_products
from .reports import pricelist_report
from .schemas import (
    AttributeLineCreate,
    AttributeLineResponse,
    AttributeLinesPut,
    ClosestCombinationRequest,
    ClosestCombinationResponse,
    PossibleCombinationsResponse,
    PricelistCreate,
    PricelistItemCreate,
    PricelistItemResponse,
    PricelistItemUpdate,
    PricelistReportResponse,
    PricelistResponse,
    PricelistUpdate,
    PricingEntry,
    ProductAttributeCreate,
    ProductAttributeResponse,
    ProductAttributeUpdate,
    ProductAttributeValueCreate,
    ProductAttributeValueResponse,
    ProductAttributeValueUpdate,
    ProductCategoryCreate,
    ProductCategoryResponse,
    ProductCategoryUpdate,
    ProductImageResponse,
    ProductImportResult,
    ProductImportRow,
    ProductPackagingCreate,
    ProductPackagingResponse,
    ProductPackagingUpdate,
    ProductSearchResult,
    ProductSettingsResponse,
    ProductSettingsUpdate,
    ProductSupplierCreate,
    ProductSupplierResponse,
    ProductSupplierUpdate,
    ProductTemplateCreate,
    ProductTemplateGroup,
    ProductTemplateResponse,
    ProductTemplateUpdate,
    ProductTemplateWithVariantsResponse,
    ProductVariantResponse,
    ProductVariantUpdate,
    PTAVExclusionCreate,
    PTAVExclusionResponse,
    PTAVResponse,
    PTAVUpdate,
    UoMCategoryCreate,
    UoMCategoryResponse,
    UoMCategoryUpdate,
    UoMCreate,
    UoMResponse,
    UoMUpdate,
    VariantOnDemandCreate,
)
from .services import (
    ProductGrouping,
    add_attribute_line,
    add_attribute_value,
    add_ptav_exclusion,
    archive_product_template,
    closest_combination,
    copy_product_template,
    copy_product_variant,
    create_packaging,
    create_product_attribute,
    create_product_category,
    create_product_template,
    create_supplier,
    create_uom,
    create_uom_category,
    create_variant_for_template,
    delete_attribute_value,
    delete_packaging,
    delete_product_attribute,
    delete_product_category,
    delete_product_image,
    delete_product_template,
    delete_product_variant,
    delete_supplier,
    delete_uom,
    delete_uom_category,
    get_packaging,
    get_product_attribute,
    get_product_category,
    get_product_template,
    get_product_variant,
    get_settings,
    get_supplier,
    list_attribute_lines,
    list_packagings,
    list_possible_combinations,
    list_product_attributes,
    list_product_categories,
    list_suppliers,
    list_template_images,
    list_uom_categories,
    list_uoms,
    list_variants_for_template,
    product_template_groups,
    product_templates_query,
    remove_attribute_line,
    remove_ptav_exclusion,
    resolve_variant_image,
    search_products,
    select_seller,
    set_attribute_lines,
    update_attribute_value,
    update_packaging,
    update_product_attribute,
    update_product_category,
    update_product_template,
    update_product_variant,
    update_ptav,
    update_settings,
    update_supplier,
    update_uom,
    update_uom_category,
    upload_template_image,
    upload_variant_image,
)

router = APIRouter()


# ── Product Settings (§7) ──────────────────────────────────────────────────────


@router.get("/settings/", response_model=ProductSettingsResponse)
def get_settings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return get_settings(db, company_id)


@router.put("/settings/", response_model=ProductSettingsResponse)
def update_settings_endpoint(
    data: ProductSettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_configure),  # settings are configuration (NAP-218)
):
    return update_settings(db, company_id, data)


# ── UoM Categories ────────────────────────────────────────────────────────────


@router.get("/uom-categories", response_model=Page[UoMCategoryResponse])
def list_uom_categories_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    include_archived: bool = Query(False),
):
    return paginate(
        list_uom_categories(db, company_id, include_archived=include_archived)
    )


@router.post(
    "/uom-categories",
    response_model=UoMCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_uom_category_endpoint(
    data: UoMCategoryCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_configure),
):
    return create_uom_category(db, company_id, data)


@router.patch("/uom-categories/{cat_id}", response_model=UoMCategoryResponse)
def update_uom_category_endpoint(
    cat_id: UUID,
    data: UoMCategoryUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_configure),
):
    return update_uom_category(db, company_id, cat_id, data)


@router.delete("/uom-categories/{cat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_uom_category_endpoint(
    cat_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_configure),
):
    delete_uom_category(db, company_id, cat_id)


# ── UoMs ──────────────────────────────────────────────────────────────────────


@router.get("/uoms", response_model=Page[UoMResponse])
def list_uoms_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    category_id: UUID | None = Query(None),
    include_archived: bool = Query(False),
):
    return paginate(
        list_uoms(
            db, company_id, category_id=category_id, include_archived=include_archived
        )
    )


@router.post("/uoms", response_model=UoMResponse, status_code=status.HTTP_201_CREATED)
def create_uom_endpoint(
    data: UoMCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_configure),
):
    return create_uom(db, company_id, data)


@router.patch("/uoms/{uom_id}", response_model=UoMResponse)
def update_uom_endpoint(
    uom_id: UUID,
    data: UoMUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_configure),
):
    return update_uom(db, company_id, uom_id, data)


@router.delete("/uoms/{uom_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_uom_endpoint(
    uom_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_configure),
):
    delete_uom(db, company_id, uom_id)


# ── Product Categories ────────────────────────────────────────────────────────


@router.get(
    "/categories/valuation-defaults",
    response_model=dict[str, UUID | None],
    summary="The stock accounts an Automated category would use",
)
def valuation_defaults_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    """Which account each blank field resolves to, before anything is saved.

    The form used to render five empty selects labelled "from the chart of
    accounts" — a description of the rule rather than its result, so nobody
    could see which accounts they were about to get until after saving. Worse,
    an empty select and a genuinely unset account looked identical, which is the
    state that later refuses a receipt.

    Serving the resolution keeps it in one place. The frontend knowing that
    Stock Valuation means code 1210 would be the same mapping written twice, and
    the copy nobody maintains is the one that goes wrong.

    Declared **above** ``/categories/{cat_id}`` on purpose: FastAPI matches in
    order, so the other way round this path is swallowed as a category id and
    comes back a 422.
    """
    from .services import resolve_default_valuation_accounts

    return resolve_default_valuation_accounts(db, company_id)


@router.get("/categories", response_model=Page[ProductCategoryResponse])
def list_product_categories_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    _=Depends(require_products_read),
):
    return paginate(
        list_product_categories(db, company_id, q=q, include_archived=include_archived)
    )


@router.get("/categories/{cat_id}", response_model=ProductCategoryResponse)
def get_product_category_endpoint(
    cat_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return get_product_category(db, company_id, cat_id)


@router.post(
    "/categories",
    response_model=ProductCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_product_category_endpoint(
    data: ProductCategoryCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_create),
):
    return create_product_category(db, company_id, data)


@router.put("/categories/{cat_id}", response_model=ProductCategoryResponse)
def update_product_category_endpoint(
    cat_id: UUID,
    data: ProductCategoryUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    return update_product_category(db, company_id, cat_id, data)


@router.delete("/categories/{cat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product_category_endpoint(
    cat_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_delete),
):
    delete_product_category(db, company_id, cat_id)


# ── Product Attributes ────────────────────────────────────────────────────────


@router.get("/attributes", response_model=Page[ProductAttributeResponse])
def list_product_attributes_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_archived: bool = Query(default=False),
    _=Depends(require_products_read),
):
    return paginate(
        list_product_attributes(db, company_id, include_archived=include_archived)
    )


@router.get("/attributes/{attr_id}", response_model=ProductAttributeResponse)
def get_product_attribute_endpoint(
    attr_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return get_product_attribute(db, company_id, attr_id)


@router.post(
    "/attributes",
    response_model=ProductAttributeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_product_attribute_endpoint(
    data: ProductAttributeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_create),
):
    return create_product_attribute(db, company_id, data)


@router.put("/attributes/{attr_id}", response_model=ProductAttributeResponse)
def update_product_attribute_endpoint(
    attr_id: UUID,
    data: ProductAttributeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    return update_product_attribute(db, company_id, attr_id, data)


@router.delete("/attributes/{attr_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product_attribute_endpoint(
    attr_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_delete),
):
    delete_product_attribute(db, company_id, attr_id)


@router.post(
    "/attributes/{attr_id}/values",
    response_model=ProductAttributeValueResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_attribute_value_endpoint(
    attr_id: UUID,
    data: ProductAttributeValueCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    return add_attribute_value(db, company_id, attr_id, data)


@router.put(
    "/attributes/{attr_id}/values/{value_id}",
    response_model=ProductAttributeValueResponse,
)
def update_attribute_value_endpoint(
    attr_id: UUID,
    value_id: UUID,
    data: ProductAttributeValueUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    return update_attribute_value(db, company_id, attr_id, value_id, data)


@router.delete(
    "/attributes/{attr_id}/values/{value_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_attribute_value_endpoint(
    attr_id: UUID,
    value_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    delete_attribute_value(db, company_id, attr_id, value_id)


# ── Product Packaging (§4.10 — fixed path, MUST precede /{template_id}) ───────
# The packaging_enabled flag gates the UI only; the API stays open (§13).


@router.get("/packaging", response_model=Page[ProductPackagingResponse])
def list_packagings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    product_id: UUID | None = Query(None),
    include_archived: bool = Query(False),
    _=Depends(require_products_read),
):
    return paginate(
        list_packagings(
            db, company_id, product_id=product_id, include_archived=include_archived
        )
    )


@router.get("/packaging/{packaging_id}", response_model=ProductPackagingResponse)
def get_packaging_endpoint(
    packaging_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return get_packaging(db, company_id, packaging_id)


@router.post(
    "/packaging",
    response_model=ProductPackagingResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_packaging_endpoint(
    data: ProductPackagingCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_create),
):
    return create_packaging(db, company_id, data)


@router.put("/packaging/{packaging_id}", response_model=ProductPackagingResponse)
def update_packaging_endpoint(
    packaging_id: UUID,
    data: ProductPackagingUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    return update_packaging(db, company_id, packaging_id, data)


@router.delete("/packaging/{packaging_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_packaging_endpoint(
    packaging_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_delete),
):
    delete_packaging(db, company_id, packaging_id)


# ── Pricing (D-7, §5.3 — fixed path, MUST precede /{template_id}) ────────────


@router.get("/pricing", response_model=list[PricingEntry])
def pricing_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    product_ids: list[UUID] = Query(...),
    pricelist_id: UUID | None = Query(None),
    quantity: Decimal = Query(Decimal("1")),
    partner_id: UUID | None = Query(None),
    date: datetime | None = Query(None),
    uom_id: UUID | None = Query(None),
    _=Depends(require_products_read),
):
    """§5.3 resolution — explicit params, no context magic (D-7). Any
    product reader may price (§6.1); standard_price-based rules return only
    the derived sale price (D-13)."""
    return price_products(
        db,
        company_id,
        product_ids=product_ids,
        pricelist_id=pricelist_id,
        quantity=quantity,
        partner_id=partner_id,
        date=date,
        uom_id=uom_id,
    )


# ── Pricelists (§4.12/§4.13 — fixed path, MUST precede /{template_id}) ───────


@router.get("/pricelists/report", response_model=PricelistReportResponse)
def pricelist_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    pricelist_id: UUID | None = Query(None),
    product_ids: list[UUID] | None = Query(None),
    quantities: list[int] | None = Query(None),
    _=Depends(require_products_read),
):
    """D-20 report grid — JSON only (PDF deferred); registered BEFORE the
    dynamic /pricelists/{pricelist_id} route."""
    return pricelist_report(
        db,
        company_id,
        pricelist_id=pricelist_id,
        product_ids=product_ids,
        quantities=quantities,
    )


@router.get("/pricelists", response_model=Page[PricelistResponse])
def list_pricelists_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    include_archived: bool = Query(False),
    _=Depends(require_products_read),
):
    return paginate(list_pricelists(db, company_id, include_archived=include_archived))


@router.get("/pricelists/{pricelist_id}", response_model=PricelistResponse)
def get_pricelist_endpoint(
    pricelist_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return get_pricelist(db, company_id, pricelist_id)


@router.post(
    "/pricelists",
    response_model=PricelistResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_pricelist_endpoint(
    data: PricelistCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_create),
):
    return create_pricelist(db, company_id, data)


@router.put("/pricelists/{pricelist_id}", response_model=PricelistResponse)
def update_pricelist_endpoint(
    pricelist_id: UUID,
    data: PricelistUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    return update_pricelist(db, company_id, pricelist_id, data)


@router.delete("/pricelists/{pricelist_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pricelist_endpoint(
    pricelist_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_delete),
):
    """409 while any item of another pricelist uses this one as its
    formula base (product_pricelist.py:350-357)."""
    delete_pricelist(db, company_id, pricelist_id)


@router.get(
    "/pricelists/{pricelist_id}/items",
    response_model=list[PricelistItemResponse],
)
def list_pricelist_items_endpoint(
    pricelist_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return list_pricelist_items(db, company_id, pricelist_id)


@router.post(
    "/pricelists/{pricelist_id}/items",
    response_model=PricelistItemResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_pricelist_item_endpoint(
    pricelist_id: UUID,
    data: PricelistItemCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_create),
):
    return create_pricelist_item(db, company_id, pricelist_id, data)


@router.put(
    "/pricelists/{pricelist_id}/items/{item_id}",
    response_model=PricelistItemResponse,
)
def update_pricelist_item_endpoint(
    pricelist_id: UUID,
    item_id: UUID,
    data: PricelistItemUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    return update_pricelist_item(db, company_id, pricelist_id, item_id, data)


@router.delete(
    "/pricelists/{pricelist_id}/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_pricelist_item_endpoint(
    pricelist_id: UUID,
    item_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_delete),
):
    delete_pricelist_item(db, company_id, pricelist_id, item_id)


# ── Typeahead search (D-6a — fixed path, MUST precede /{template_id}) ────────


@router.get("/search", response_model=list[ProductSearchResult])
def search_products_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str = Query(""),
    partner_id: UUID | None = Query(None),
    include_archived: bool = Query(False),
    limit: int = Query(20, ge=1, le=100),
    operator: str = Query("ilike"),
    _=Depends(require_products_read),
):
    """Odoo name_search cascade: exact code → exact barcode → code-ilike →
    name-ilike → [CODE] extraction → supplier-code fallback (partner_id)."""
    return search_products(
        db,
        company_id,
        q=q,
        partner_id=partner_id,
        include_archived=include_archived,
        limit=limit,
        operator=operator,
    )


# ── Product Supplierinfo (§4.11 — fixed path, MUST precede /{template_id}) ───


@router.get("/suppliers", response_model=Page[ProductSupplierResponse])
def list_suppliers_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    product_tmpl_id: UUID | None = Query(None),
    product_id: UUID | None = Query(None),
    partner_id: UUID | None = Query(None),
    include_archived: bool = Query(False),
    _=Depends(require_products_read),
):
    """include_archived=False hides date-expired vendor lines (§8.9)."""
    return paginate(
        list_suppliers(
            db,
            company_id,
            product_tmpl_id=product_tmpl_id,
            product_id=product_id,
            partner_id=partner_id,
            include_archived=include_archived,
        )
    )


@router.get("/suppliers/{supplier_id}", response_model=ProductSupplierResponse)
def get_supplier_endpoint(
    supplier_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return get_supplier(db, company_id, supplier_id)


@router.post(
    "/suppliers",
    response_model=ProductSupplierResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_supplier_endpoint(
    data: ProductSupplierCreate,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_create),
):
    return create_supplier(db, company_id, data, actor_id=user.user_id)


@router.put("/suppliers/{supplier_id}", response_model=ProductSupplierResponse)
def update_supplier_endpoint(
    supplier_id: UUID,
    data: ProductSupplierUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_update),
):
    return update_supplier(db, company_id, supplier_id, data, actor_id=user.user_id)


@router.delete("/suppliers/{supplier_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_supplier_endpoint(
    supplier_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_delete),
):
    delete_supplier(db, company_id, supplier_id, actor_id=user.user_id)


# ── Product Templates ─────────────────────────────────────────────────────────


# Templates live at the module ROOT (/api/v1/products, PROD-204b) — the
# /templates prefix is retired. NOTE: keep every fixed-path route (categories,
# attributes, settings, uoms, variants) registered BEFORE these dynamic
# /{template_id} routes; FastAPI matches in registration order.


# ── Bulk import ───────────────────────────────────────────────────────────────
# Fixed paths, so ahead of the dynamic /{template_id} routes (see NOTE above).
# The same right as creating one product by hand: an import is that, repeated,
# and Inventory Users, Managers and Admins all hold it (via inventory:create).


def _import_result(outcome, *, imported: bool) -> ProductImportResult:
    return ProductImportResult(
        imported=imported,
        total_rows=len(outcome.rows),
        to_create=outcome.to_create,
        to_skip=outcome.to_skip,
        errors=outcome.errors,
        unknown_categories=outcome.unknown_categories,
        ignored_columns=outcome.ignored_columns,
        rows=[
            ProductImportRow(
                row=r.row,
                action=r.action,
                name=r.name,
                default_code=r.default_code,
                category=r.category,
                messages=r.messages,
                product_id=r.product_id,
            )
            for r in outcome.rows
        ],
    )


@router.get(
    "/import/template",
    summary="The spreadsheet to fill in for a bulk product import",
    response_class=Response,
)
def product_import_template_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_create),
):
    """An .xlsx with the columns, an example row, how to fill each one, and
    this tenant's own categories, units and vendors to pick from."""
    return Response(
        content=bulk_import.template_workbook(db, company_id),
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": 'attachment; filename="product-import-template.xlsx"'
        },
    )


@router.post(
    "/import/preview",
    response_model=ProductImportResult,
    summary="Check a product file and say what importing it would do",
)
async def product_import_preview_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    file: UploadFile = File(...),
    _=Depends(require_products_create),
):
    """Row by row: create, skip (the reference already exists) or error, with
    the reason. Writes nothing.

    Its own endpoint rather than a flag on the import, so "show me" can never
    be one mistyped parameter away from "do it".
    """
    content = await file.read()
    outcome = bulk_import.check_file(db, company_id, content, file.filename or "")
    return _import_result(outcome, imported=False)


@router.post(
    "/import",
    response_model=ProductImportResult,
    summary="Import products from a file: the good rows, leaving the rest out",
)
async def product_import_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    file: UploadFile = File(...),
    _=Depends(require_products_create),
):
    """Checks the file again exactly as the preview did, then creates every row
    marked create. Rows that were skipped or had errors are left out, and the
    result says which and why."""
    content = await file.read()
    outcome = bulk_import.import_file(db, company_id, content, file.filename or "")
    return _import_result(outcome, imported=True)


_ARCHIVED_ONLY_HELP = (
    "Only the archived ones. What a filter labelled 'Archived' means — "
    "`include_archived` merely stops hiding them, which shows more rows "
    "rather than fewer."
)


# Fixed path, so ahead of the dynamic /{template_id} routes (see NOTE above).
@router.get(
    "/groups",
    response_model=list[ProductTemplateGroup],
    summary="Headings of the grouped product list, with how many match each",
)
def list_product_template_groups_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    by: ProductGrouping = Query(...),
    q: str | None = Query(None),
    type: ProductType | None = Query(None),
    categ_id: UUID | None = Query(None),
    sale_ok: bool | None = Query(None),
    purchase_ok: bool | None = Query(None),
    include_archived: bool = Query(False),
    archived_only: bool = Query(False, description=_ARCHIVED_ONLY_HELP),
    _=Depends(require_products_read),
):
    """Each category (or type) and its count, under the list's own filters.

    The products under a heading are asked for separately, a page at a time,
    with `GET /products?group_by=…&group_key=<key>` — so opening a grouped list
    never means loading the catalogue.
    """
    return product_template_groups(
        db,
        company_id,
        by,
        q=q,
        type=type,
        categ_id=categ_id,
        sale_ok=sale_ok,
        purchase_ok=purchase_ok,
        include_archived=include_archived,
        archived_only=archived_only,
    )


@router.get("", response_model=Page[ProductTemplateResponse])
def list_product_templates_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None),
    type: ProductType | None = Query(None),
    categ_id: UUID | None = Query(None),
    sale_ok: bool | None = Query(None),
    purchase_ok: bool | None = Query(None),
    include_archived: bool = Query(False),
    archived_only: bool = Query(False, description=_ARCHIVED_ONLY_HELP),
    sort: str | None = Query(None),
    group_by: ProductGrouping | None = Query(
        None, description="With group_key: only the products under one heading"
    ),
    group_key: str | None = Query(
        None,
        description="A key from /products/groups — a category id, 'none' for "
        "uncategorized, or a product type",
    ),
    user=Depends(require_products_read),
):
    """One page of the catalogue, filtered, sorted and paged in SQL.

    Responses and stock figures are built for the page only — the catalogue
    grows without bound, and building every product to return fifty was the
    cost of opening this list.
    """
    query, build = product_templates_query(
        db,
        company_id,
        q=q,
        type=type,
        categ_id=categ_id,
        sale_ok=sale_ok,
        purchase_ok=purchase_ok,
        include_archived=include_archived,
        archived_only=archived_only,
        sort=sort,
        group_by=group_by if group_key is not None else None,
        group_key=group_key,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
    )
    return paginate_query(db, query, transformer=build)


@router.post(
    "",
    response_model=ProductTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_product_template_endpoint(
    data: ProductTemplateCreate,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_create),
):
    return create_product_template(
        db,
        company_id,
        data,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
        actor_id=user.user_id,
    )


@router.get("/{template_id}", response_model=ProductTemplateResponse)
def get_product_template_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    partner_id: UUID | None = Query(None),
    user=Depends(require_products_read),
):
    """`partner_id` applies the D-7 supplier alias override (§5.4)."""
    return get_product_template(
        db,
        company_id,
        template_id,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
        partner_id=partner_id,
    )


@router.put("/{template_id}", response_model=ProductTemplateResponse)
def update_product_template_endpoint(
    template_id: UUID,
    data: ProductTemplateUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_update),
):
    return update_product_template(
        db,
        company_id,
        template_id,
        data,
        can_update_cost=user_has_permission(
            db, user.user_id, "products", "update_cost"
        ),
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
    )


@router.post(
    "/{template_id}/copy",
    response_model=ProductTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
def copy_product_template_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_create),
):
    return copy_product_template(
        db,
        company_id,
        template_id,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
    )


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_product_template_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    hard: bool = Query(False),
    _=Depends(require_products_delete),
):
    """Default is a soft archive (Odoo active=False). ``hard=true`` permanently
    deletes, or 409s if the product is referenced elsewhere (D-5)."""
    if hard:
        delete_product_template(db, company_id, template_id)
    else:
        archive_product_template(db, company_id, template_id)


@router.get("/{template_id}/label")
def product_label_pdf_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    kind: Literal["label", "barcode"] = Query("label"),
    format: Literal["a4", "ql800"] = Query("a4"),
    _=Depends(require_products_read),
):
    """Odoo product report_*label / report_*barcode port — one label per active
    variant as a PDF (A4 grid or QL-800 single-label). `kind` toggles the price
    row (labels show it, barcodes don't)."""
    pdf = render_labels_pdf(db, company_id, template_id, kind=kind, fmt=format)
    return Response(
        content=pdf,
        media_type="application/pdf",
    )


@router.get("/{template_id}/variants", response_model=Page[ProductVariantResponse])
def list_variants_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    include_archived: bool = Query(False),
    user=Depends(require_products_read),
):
    return paginate(
        list_variants_for_template(
            db,
            company_id,
            template_id,
            include_archived=include_archived,
            can_read_cost=user_has_permission(
                db, user.user_id, "products", "read_cost"
            ),
        )
    )


@router.post(
    "/{template_id}/create-variant",
    response_model=ProductVariantResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_variant_on_demand_endpoint(
    template_id: UUID,
    data: VariantOnDemandCreate,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_create),
):
    """§5.1 on-demand creation for dynamic templates (D-5/§4.3 rules)."""
    return create_variant_for_template(
        db,
        company_id,
        template_id,
        data,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
    )


@router.get(
    "/{template_id}/attribute-lines",
    response_model=list[AttributeLineResponse],
)
def list_attribute_lines_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    """§8.3 read surface: lines with their PTAVs (price_extra, ptav_active,
    exclusions)."""
    return list_attribute_lines(db, company_id, template_id)


@router.put(
    "/{template_id}/attribute-values/{ptav_id}",
    response_model=PTAVResponse,
)
def update_ptav_endpoint(
    template_id: UUID,
    ptav_id: UUID,
    data: PTAVUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    """§8.3 — price_extra / ptav_active only; lifecycle is engine-managed."""
    return update_ptav(db, company_id, template_id, ptav_id, data)


# Line/value edits and the exclusion editor are guarded by products update
# (formerly the separate product_attributes sub-app; merged into products).
@router.put(
    "/{template_id}/attribute-lines",
    response_model=ProductTemplateWithVariantsResponse,
)
def set_attribute_lines_endpoint(
    template_id: UUID,
    data: AttributeLinesPut,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_update),
):
    """D-6b declarative set — diffs, reactivates archived lines, and runs the
    §5.1 regeneration in one transaction."""
    return set_attribute_lines(
        db,
        company_id,
        template_id,
        data,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
    )


@router.post("/{template_id}/attribute-lines", status_code=status.HTTP_204_NO_CONTENT)
def add_attribute_line_endpoint(
    template_id: UUID,
    data: AttributeLineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    add_attribute_line(db, company_id, template_id, data)


@router.delete(
    "/{template_id}/attribute-lines/{line_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_attribute_line_endpoint(
    template_id: UUID,
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    remove_attribute_line(db, company_id, template_id, line_id)


# ── Configurator support (D-6, PROD-207a) — read-level guards ─────────────────


@router.get(
    "/{template_id}/possible-combinations",
    response_model=PossibleCombinationsResponse,
)
def possible_combinations_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    _=Depends(require_products_read),
):
    """§5.2 pruning iterator, paginated — combinations yielded in
    attribute-sequence then value-sequence order."""
    return list_possible_combinations(
        db, company_id, template_id, offset=offset, limit=limit
    )


@router.post(
    "/{template_id}/closest-combination",
    response_model=ClosestCombinationResponse,
)
def closest_combination_endpoint(
    template_id: UUID,
    data: ClosestCombinationRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    """§5.2 closest completion — drops the LAST given value on failure."""
    return closest_combination(db, company_id, template_id, data)


@router.get(
    "/{template_id}/seller",
    response_model=ProductSupplierResponse | None,
)
def select_seller_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    partner_id: UUID | None = Query(None),
    quantity: Decimal | None = Query(None),
    date: dt_date | None = Query(None),
    uom_id: UUID | None = Query(None),
    variant_id: UUID | None = Query(None),
    _=Depends(require_products_read),
):
    """§5.4 seller selection — returns the selected vendor line or null."""
    seller = select_seller(
        db,
        company_id,
        template_id,
        variant_id=variant_id,
        partner_id=partner_id,
        quantity=quantity,
        date=date,
        uom_id=uom_id,
    )
    return None if seller is None else get_supplier(db, company_id, seller.id)


@router.post(
    "/{template_id}/attribute-values/{ptav_id}/exclusions",
    response_model=PTAVExclusionResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_ptav_exclusion_endpoint(
    template_id: UUID,
    ptav_id: UUID,
    data: PTAVExclusionCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    """§4.8 exclusion owned by the PTAV — the write triggers §5.1
    regeneration (product_attribute.py:470-473)."""
    return add_ptav_exclusion(db, company_id, template_id, ptav_id, data)


@router.delete(
    "/{template_id}/attribute-values/{ptav_id}/exclusions/{exclusion_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_ptav_exclusion_endpoint(
    template_id: UUID,
    ptav_id: UUID,
    exclusion_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    remove_ptav_exclusion(db, company_id, template_id, ptav_id, exclusion_id)


# ── Product Variants ──────────────────────────────────────────────────────────


@router.get("/variants/{variant_id}", response_model=ProductVariantResponse)
def get_product_variant_endpoint(
    variant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    partner_id: UUID | None = Query(None),
    user=Depends(require_products_read),
):
    """`partner_id` applies the D-7 supplier alias override (§5.4)."""
    return get_product_variant(
        db,
        company_id,
        variant_id,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
        partner_id=partner_id,
    )


@router.put("/variants/{variant_id}", response_model=ProductVariantResponse)
@router.patch("/variants/{variant_id}", response_model=ProductVariantResponse)
def update_product_variant_endpoint(
    variant_id: UUID,
    data: ProductVariantUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_update),
):
    """True variant fields only (D-1); cost writes gated by update_cost
    (D-13); lst_price writes go through the template (§4.3 inverse)."""
    return update_product_variant(
        db,
        company_id,
        variant_id,
        data,
        can_update_cost=user_has_permission(
            db, user.user_id, "products", "update_cost"
        ),
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
    )


@router.delete("/variants/{variant_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product_variant_endpoint(
    variant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_delete),
):
    """D-5 delete-or-archive; deleting the last variant of a non-dynamic
    template deletes the template (§4.3)."""
    delete_product_variant(db, company_id, variant_id)


@router.post(
    "/variants/{variant_id}/copy",
    response_model=ProductVariantResponse,
    status_code=status.HTTP_201_CREATED,
)
def copy_product_variant_endpoint(
    variant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_products_create),
):
    """Variant copy is disabled — copies the whole template and returns the
    copy's first variant (product.py:419-432)."""
    return copy_product_variant(
        db,
        company_id,
        variant_id,
        can_read_cost=user_has_permission(db, user.user_id, "products", "read_cost"),
    )


# ── Product Images ────────────────────────────────────────────────────────────


@router.get("/{template_id}/images", response_model=list[ProductImageResponse])
def list_template_images_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    return list_template_images(db, company_id, template_id)


@router.post(
    "/{template_id}/images",
    response_model=ProductImageResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_template_image_endpoint(
    template_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    file: UploadFile,
    _=Depends(require_products_update),
):
    """D-11: stores the original + 1024/512/256/128 renditions."""
    return upload_template_image(db, company_id, template_id, file)


@router.post(
    "/variants/{variant_id}/images",
    response_model=ProductImageResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_variant_image_endpoint(
    variant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    file: UploadFile,
    _=Depends(require_products_update),
):
    """D-11 inverse rule: ≤1 active variant writes to the template instead."""
    return upload_variant_image(db, company_id, variant_id, file)


@router.get(
    "/variants/{variant_id}/image",
    response_model=ProductImageResponse | None,
)
def resolve_variant_image_endpoint(
    variant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_read),
):
    """Variant image with template fallback (D-11)."""
    return resolve_variant_image(db, company_id, variant_id)


@router.delete("/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product_image_endpoint(
    image_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_products_update),
):
    delete_product_image(db, company_id, image_id)
