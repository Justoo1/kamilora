import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: mockReplace })),
}));

const mockLogin = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    login: mockLogin,
    loginWithSSO: jest.fn(),
    confirmOtp: jest.fn(),
    resendOtp: jest.fn(),
  }),
}));

import LoginPage from "@/app/(auth)/login/page";

function signIn() {
  fireEvent.change(screen.getByLabelText(/email address/i), {
    target: { value: "jay@example.com" },
  });
  fireEvent.change(screen.getByLabelText(/^password$/i), {
    target: { value: "Secret123!" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
}

afterEach(() => jest.clearAllMocks());

describe("login page — email code step", () => {
  it("opens the code dialog when the password is accepted", async () => {
    mockLogin.mockResolvedValue({
      type: "otp_required",
      challengeId: "ch-1",
      emailHint: "j***@example.com",
      expiresIn: 300,
      resendIn: 30,
    });
    render(<LoginPage />);
    signIn();

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText(/check your email/i)).toBeInTheDocument();
    expect(screen.getByText("j***@example.com")).toBeInTheDocument();
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("backing out of the code step clears the password", async () => {
    mockLogin.mockResolvedValue({
      type: "otp_required",
      challengeId: "ch-1",
      emailHint: "j***@example.com",
      expiresIn: 300,
      resendIn: 30,
    });
    render(<LoginPage />);
    signIn();
    fireEvent.click(await screen.findByRole("button", { name: /different account/i }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByLabelText(/^password$/i)).toHaveValue("");
  });

  it("still goes straight in when no code is required", async () => {
    mockLogin.mockResolvedValue({ type: "success" });
    render(<LoginPage />);
    signIn();
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/apps"));
  });

  it("continues to the page the user was sent to sign in from", async () => {
    window.history.pushState({}, "", "/login?next=%2Fhr%2Femployees%3Ftab%3Dtraining");
    try {
      mockLogin.mockResolvedValue({ type: "success" });
      render(<LoginPage />);
      signIn();
      await waitFor(() =>
        expect(mockReplace).toHaveBeenCalledWith("/hr/employees?tab=training"),
      );
    } finally {
      window.history.pushState({}, "", "/");
    }
  });
});
