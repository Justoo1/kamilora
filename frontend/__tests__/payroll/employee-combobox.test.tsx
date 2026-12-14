/**
 * The new-profile employee picker searches on the server rather than loading
 * every employee: opening it asks for the first matches, typing asks again
 * with the text (once, after a pause), and picking hands back the employee.
 */

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { EmployeeCombobox, EMPLOYEE_SEARCH_LIMIT } from "@/components/payroll/EmployeeCombobox";
import { employeeOptions } from "@/lib/payroll";

jest.mock("@/lib/payroll", () => ({ employeeOptions: jest.fn() }));
const mockOptions = employeeOptions as jest.MockedFunction<typeof employeeOptions>;

const ADJOA = { id: "e1", name: "Adjoa Mensah", employee_number: "EMP-001", department: "Teaching" };
const KOFI = { id: "e2", name: "Kofi Boateng", employee_number: "EMP-002", department: null };

beforeEach(() => {
  jest.useFakeTimers();
  mockOptions.mockReset();
  mockOptions.mockImplementation(async (q?: string) =>
    q ? [ADJOA, KOFI].filter((e) => e.name.toLowerCase().includes(q.toLowerCase())) : [ADJOA, KOFI],
  );
});
afterEach(() => jest.useRealTimers());

it("asks the server for matches as the user types, and returns the pick", async () => {
  const onChange = jest.fn();
  render(<EmployeeCombobox value={null} onChange={onChange} inputId="emp" />);
  const input = screen.getByRole("combobox");

  fireEvent.focus(input);
  await act(async () => {
    jest.runOnlyPendingTimers();
  });
  expect(mockOptions).toHaveBeenLastCalledWith(undefined, EMPLOYEE_SEARCH_LIMIT);
  expect(await screen.findByText("Kofi Boateng")).toBeInTheDocument();
  expect(screen.getByText("EMP-001 · Teaching")).toBeInTheDocument();

  // Typing debounces: three keystrokes, one request, with the final text.
  mockOptions.mockClear();
  fireEvent.change(input, { target: { value: "a" } });
  fireEvent.change(input, { target: { value: "ad" } });
  fireEvent.change(input, { target: { value: "adj" } });
  expect(mockOptions).not.toHaveBeenCalled();
  await act(async () => {
    jest.advanceTimersByTime(300);
  });
  expect(mockOptions).toHaveBeenCalledTimes(1);
  expect(mockOptions).toHaveBeenCalledWith("adj", EMPLOYEE_SEARCH_LIMIT);
  await waitFor(() => expect(screen.queryByText("Kofi Boateng")).not.toBeInTheDocument());

  fireEvent.mouseDown(screen.getByText("Adjoa Mensah"));
  expect(onChange).toHaveBeenCalledWith({ id: "e1", name: "Adjoa Mensah" });
});

it("says when nothing matches", async () => {
  render(<EmployeeCombobox value={null} onChange={jest.fn()} />);
  const input = screen.getByRole("combobox");
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: "zzz" } });
  await act(async () => {
    jest.advanceTimersByTime(300);
  });
  expect(await screen.findByText("No employee without a pay profile matches.")).toBeInTheDocument();
});

it("shows the picked employee and clears it", () => {
  const onChange = jest.fn();
  render(<EmployeeCombobox value={{ id: "e1", name: "Adjoa Mensah" }} onChange={onChange} />);
  expect(screen.getByTestId("employee-picked")).toHaveTextContent("Adjoa Mensah");
  fireEvent.click(screen.getByRole("button", { name: "Clear employee" }));
  expect(onChange).toHaveBeenCalledWith(null);
});
