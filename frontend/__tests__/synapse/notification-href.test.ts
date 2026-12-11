/** Where a notification opens: a "New SOP to read" notice opens My Readings
 *  for that SOP; anything else opens its record. */

import { notificationHref } from "@/lib/synapse";

it("opens My Readings for a new-SOP-to-read notice", () => {
  expect(
    notificationHref({
      res_model: "sop_documents",
      res_id: "doc-1",
      preview: "New SOP to read: Cleaning of the Animal Facility\n\nAn updated revision…",
    }),
  ).toBe("/sop-tracker/readings?document_id=doc-1");
});

it("opens the record for any other notice", () => {
  expect(
    notificationHref({ res_model: "sop_documents", res_id: "doc-1", preview: "Document archived: X" }),
  ).toBe("/sop-tracker/documents/doc-1");
  expect(notificationHref({ res_model: "employees", res_id: "e-1", preview: null })).toBe(
    "/hr/employees/e-1",
  );
});
