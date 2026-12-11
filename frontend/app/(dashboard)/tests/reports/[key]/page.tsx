import { ReportView } from "../../components/ReportView";

// Every report, the census and Odoo's two group reports included, on the
// one screen. The old fixed pages (/census, /due-dates, /pain-category) land
// here by the same address.
export default async function ReportPage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  return <ReportView reportKey={key} />;
}
