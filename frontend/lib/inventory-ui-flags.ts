/**
 * Inventory surfaces switched off while the module is being trimmed.
 *
 * Every one of these is scheduled for **deletion**, not permanent hiding. They
 * are flags rather than deletions today only so the decision can be reversed
 * cheaply while the walkthrough is still being run — nobody has to reconstruct
 * a screen from git history to look at it again.
 *
 * One file so the answer to "what is hidden right now" is a single read, and
 * removal is a grep for the constant rather than an archaeology exercise.
 *
 * To turn one back on: flip it to `true`.
 * To remove one for good: grep the constant, delete each guarded block and the
 * code it guards, then delete the constant.
 */

/**
 * Barcode scanning: the Scan button on the batch register, on Physical
 * Inventory and on a stock count.
 *
 * ON since NAP-221. It was off because there was no scanner hardware in the
 * building; a barcode gun is a keyboard, so the moment one arrives every one
 * of these works with no further change.
 *
 * The global scanner it also used to gate is gone — `InventorySearch`
 * replaced it and is ungated, because typing a code resolves by exactly the
 * same rule a gun gets (`scan.match_code`), and typing is hardware everybody
 * already has.
 */
export const SHOW_SCANNING = true;

/**
 * Stock Counts — the count-a-whole-shelf sheet.
 *
 * Off because Physical Inventory already corrects a line at a time, and two
 * screens that both "fix the number" is the pair nobody can choose between.
 * Revisit when somebody actually walks a shelf with a clipboard.
 */
export const SHOW_STOCK_COUNTS = false;

/**
 * Valuation Accounts — the standalone screen for mapping stock accounts.
 *
 * Off because the same five accounts are set on the product category, where
 * the decision belongs, and are filled from the chart automatically. A second
 * place to set them is a second place for them to disagree.
 */
export const SHOW_VALUATION_ACCOUNTS = false;
