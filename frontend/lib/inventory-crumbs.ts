import type { Crumb } from "@/components/erp";

/**
 * The places an Inventory screen's breadcrumb trail can lead back to.
 *
 * Only real pages. The sidebar's Operations and Configuration are folders with
 * nothing behind them, so they are not in any trail — a crumb that cannot be
 * clicked reads like one that is broken.
 */
export const INVENTORY_CRUMB: Crumb = { label: "Inventory", href: "/inventory" };

export const REPORTING_CRUMB: Crumb = { label: "Reporting", href: "/inventory/reports" };

/** The product list is a tab of the Inventory overview; /products redirects there. */
export const PRODUCTS_CRUMB: Crumb = { label: "Products", href: "/inventory?tab=products" };

export const UOM_CRUMB: Crumb = { label: "UoM", href: "/inventory/config/uom" };

export const STOCK_COUNTS_CRUMB: Crumb = { label: "Stock Counts", href: "/inventory/counts" };
