import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ResetPasswordPage from "@/app/(auth)/reset-password/page";

const mockReplace = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: mockReplace })),
  useSearchParams: jest.fn(() => ({ get: (key: string) => (key === "token" ? "valid-token" : null) })),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    post: jest.fn(),
  },
}));

import { apiClient } from "@/lib/api-client";

afterEach(() => jest.clearAllMocks());

const VALID_PASSWORD = "Password123!";

describe("ResetPasswordPage", () => {
  it("renders the new password and confirm password fields", () => {
    render(<ResetPasswordPage />);
    expect(screen.getByLabelText(/new password/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/confirm password/i)).toBeInTheDocument();
  });

  it("renders the Update Password button", () => {
    render(<ResetPasswordPage />);
    expect(screen.getByRole("button", { name: /update password/i })).toBeInTheDocument();
  });

  it("disables submit when fields are empty", () => {
    render(<ResetPasswordPage />);
    expect(screen.getByRole("button", { name: /update password/i })).toBeDisabled();
  });

  it("shows password complexity rules when typing", () => {
    render(<ResetPasswordPage />);
    fireEvent.change(screen.getByLabelText(/new password/i), {
      target: { value: "abc" },
    });
    expect(screen.getByText(/at least 12 characters/i)).toBeInTheDocument();
    expect(screen.getByText(/one uppercase letter/i)).toBeInTheDocument();
    expect(screen.getByText(/one number/i)).toBeInTheDocument();
  });

  it("shows mismatch error when passwords differ", () => {
    render(<ResetPasswordPage />);
    fireEvent.change(screen.getByLabelText(/new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: "DifferentPass1!" },
    });
    expect(screen.getByText(/passwords do not match/i)).toBeInTheDocument();
  });

  it("disables submit when passwords do not match", () => {
    render(<ResetPasswordPage />);
    fireEvent.change(screen.getByLabelText(/new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: "DifferentPass1!" },
    });
    expect(screen.getByRole("button", { name: /update password/i })).toBeDisabled();
  });

  it("calls reset-password API with token and new password on submit", async () => {
    (apiClient.post as jest.Mock).mockResolvedValueOnce({});
    render(<ResetPasswordPage />);

    fireEvent.change(screen.getByLabelText(/new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.click(screen.getByRole("button", { name: /update password/i }));

    await waitFor(() =>
      expect(screen.getByText(/password updated/i)).toBeInTheDocument()
    );
    expect(apiClient.post).toHaveBeenCalledWith(
      "/users/reset-password",
      { token: "valid-token", new_password: VALID_PASSWORD },
      { skipAuth: true }
    );
  });

  it("shows success state after reset", async () => {
    (apiClient.post as jest.Mock).mockResolvedValueOnce({});
    render(<ResetPasswordPage />);

    fireEvent.change(screen.getByLabelText(/new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.click(screen.getByRole("button", { name: /update password/i }));

    await waitFor(() =>
      expect(screen.getByText(/redirecting you to sign in/i)).toBeInTheDocument()
    );
  });

  it("shows error message when API call fails", async () => {
    (apiClient.post as jest.Mock).mockRejectedValueOnce(new Error("Invalid or expired token"));
    render(<ResetPasswordPage />);

    fireEvent.change(screen.getByLabelText(/new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.click(screen.getByRole("button", { name: /update password/i }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Invalid or expired token")
    );
  });
});
