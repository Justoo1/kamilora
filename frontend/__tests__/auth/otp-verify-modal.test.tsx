import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";

const mockConfirmOtp = jest.fn();
const mockResendOtp = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ confirmOtp: mockConfirmOtp, resendOtp: mockResendOtp }),
}));

import { OtpVerifyModal } from "@/components/auth/OtpVerifyModal";

function renderModal(props: Partial<React.ComponentProps<typeof OtpVerifyModal>> = {}) {
  const onVerified = jest.fn();
  const onCancel = jest.fn();
  render(
    <OtpVerifyModal
      challengeId="ch-1"
      emailHint="j***@example.com"
      expiresIn={300}
      resendIn={30}
      onVerified={onVerified}
      onCancel={onCancel}
      {...props}
    />,
  );
  return { onVerified, onCancel };
}

function boxes(): HTMLInputElement[] {
  return screen.getAllByRole("textbox") as HTMLInputElement[];
}

function typeCode(code: string) {
  code.split("").forEach((ch, i) => {
    fireEvent.change(boxes()[i], { target: { value: ch } });
  });
}

afterEach(() => {
  jest.useRealTimers();
  jest.clearAllMocks();
});

describe("OtpVerifyModal", () => {
  it("shows where the code was sent and six digit boxes", () => {
    renderModal();
    expect(screen.getByText("j***@example.com")).toBeInTheDocument();
    expect(boxes()).toHaveLength(6);
    expect(screen.getByText(/code expires in/i)).toBeInTheDocument();
  });

  it("pasting a code fills every box and submits it", async () => {
    mockConfirmOtp.mockResolvedValue({ type: "success" });
    renderModal();
    fireEvent.paste(boxes()[0], {
      clipboardData: { getData: () => "123 456" },
    });
    await waitFor(() => expect(mockConfirmOtp).toHaveBeenCalledWith("ch-1", "123456", true));
  });

  it("submits by itself when the sixth digit is typed", async () => {
    mockConfirmOtp.mockResolvedValue({ type: "success" });
    renderModal();
    typeCode("654321");
    await waitFor(() => expect(mockConfirmOtp).toHaveBeenCalledWith("ch-1", "654321", true));
  });

  it("a wrong code clears the boxes and shows the attempts left", async () => {
    mockConfirmOtp.mockResolvedValue({
      type: "error",
      code: "otp_invalid",
      message: "Incorrect code.",
      attemptsLeft: 3,
    });
    renderModal();
    typeCode("000000");
    expect(await screen.findByRole("alert")).toHaveTextContent(/3 attempts left/i);
    expect(boxes().every((b) => b.value === "")).toBe(true);
  });

  it("too many wrong codes offers only a way back to sign in", async () => {
    mockConfirmOtp.mockResolvedValue({
      type: "error",
      code: "otp_attempts_exceeded",
      message: "Too many incorrect codes. Please sign in again.",
      attemptsLeft: null,
    });
    const { onCancel } = renderModal();
    typeCode("000000");
    const back = await screen.findByRole("button", { name: /back to sign in/i });
    expect(boxes().every((b) => b.disabled)).toBe(true);
    fireEvent.click(back);
    expect(onCancel).toHaveBeenCalled();
  });

  it("a right code shows the verified animation, then continues", async () => {
    jest.useFakeTimers();
    mockConfirmOtp.mockResolvedValue({ type: "success" });
    const { onVerified } = renderModal();
    typeCode("111111");
    await act(async () => {
      await jest.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByText("Verified")).toBeInTheDocument();
    expect(onVerified).not.toHaveBeenCalled();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(1500);
    });
    expect(onVerified).toHaveBeenCalled();
  });

  it("trusts the browser by default, and can be unticked", async () => {
    mockConfirmOtp.mockResolvedValue({ type: "success" });
    renderModal();
    const trust = screen.getByRole("checkbox", { name: /trust this browser/i });
    expect(trust).toBeChecked();
    fireEvent.click(trust);
    expect(trust).not.toBeChecked();
    typeCode("222222");
    await waitFor(() =>
      expect(mockConfirmOtp).toHaveBeenCalledWith("ch-1", "222222", false),
    );
  });

  it("resend is held back until its countdown ends", async () => {
    jest.useFakeTimers();
    mockResendOtp.mockResolvedValue({ type: "success", expiresIn: 300, resendIn: 30 });
    renderModal({ resendIn: 2 });
    const resend = screen.getByRole("button", { name: /resend in/i });
    expect(resend).toBeDisabled();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(3000);
    });
    const ready = screen.getByRole("button", { name: /resend code/i });
    expect(ready).toBeEnabled();
    await act(async () => {
      fireEvent.click(ready);
    });
    expect(mockResendOtp).toHaveBeenCalledWith("ch-1");
    expect(await screen.findByText(/new code is on its way/i)).toBeInTheDocument();
  });
});
