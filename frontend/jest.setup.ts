import "@testing-library/jest-dom";
import { configure } from "@testing-library/dom";

/**
 * Testing Library's default `asyncUtilTimeout` is 1000ms, which is too tight
 * for this suite.
 *
 * Several components debounce before they fetch — ProductCombobox waits 250ms,
 * PartnerCombobox 300ms — so a `findBy*` that drives one of them has already
 * spent a quarter of its budget before the first request is even made. With 36
 * suites sharing workers on a loaded machine, the remainder isn't reliably
 * enough, and the failures land as "Unable to find …" on tests that are
 * perfectly correct. Three separate suites were flaking this way (the transfer
 * form's product picker, the users group filter, the end-of-session modal),
 * each roughly one run in three.
 *
 * This weakens nothing: a genuinely broken assertion still fails, just after a
 * longer wait. It only stops the clock running out on assertions that were
 * always going to pass. Tests that need to prove something *doesn't* appear
 * should assert on absence directly rather than lean on a short timeout.
 *
 * Kept just under jest's own 5000ms test timeout on purpose. At exactly 5000
 * the test dies first, and a genuine failure reports "Exceeded timeout" with
 * no DOM — instead of Testing Library's "Unable to find an element" and the
 * markup that would tell you why.
 */
configure({ asyncUtilTimeout: 4000 });
