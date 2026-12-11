/**
 * The product name people see: page titles, sign-in pages, the launcher and
 * messages. A customer's own name and logo come from Settings → Company
 * (context/brand-context.tsx); this is the platform's name around them.
 * Set NEXT_PUBLIC_APP_NAME to rebrand a deployment; it must match the
 * backend's APP_NAME, which names the product in emails.
 */
export const PRODUCT_NAME = process.env.NEXT_PUBLIC_APP_NAME || "Kamilora";
