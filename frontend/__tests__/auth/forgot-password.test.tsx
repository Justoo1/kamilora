import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ForgotPasswordPage from "@/app/(auth)/forgot-password/page";

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: jest.fn() })),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    post: jest.fn(),
  },
}));

import { apiClient } from "@/lib/api-client";

afterEach(() => jest.clearAllMocks());

describe("ForgotPasswordPage", () => {
  it("renders the email input and submit button", () => {
    render(<ForgotPasswordPage />);
    expect(screen.getByLabelText(/email address/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /send reset link/i })).toBeInTheDocument();
  });

  it("renders the back to sign in link", () => {
    render(<ForgotPasswordPage />);
    expect(screen.getByRole("link", { name: /back to sign in/i })).toBeInTheDocument();
  });

  it("disables submit when email is empty", () => {
    render(<ForgotPasswordPage />);
    expect(screen.getByRole("button", { name: /send reset link/i })).toBeDisabled();
  });

  it("enables submit when email is entered", () => {
    render(<ForgotPasswordPage />);
    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "user@example.com" },
    });
    expect(screen.getByRole("button", { name: /send reset link/i })).not.toBeDisabled();
  });

  it("calls send-password-reset API and shows confirmation on success", async () => {
    (apiClient.post as jest.Mock).mockResolvedValueOnce({});
    render(<ForgotPasswordPage />);

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "user@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    await waitFor(() =>
      expect(screen.getByText(/check your inbox/i)).toBeInTheDocument()
    );
    expect(apiClient.post).toHaveBeenCalledWith(
      "/users/send-password-reset",
      { email: "user@example.com" },
      { skipAuth: true }
    );
  });

  it("shows the submitted email in the confirmation message", async () => {
    (apiClient.post as jest.Mock).mockResolvedValueOnce({});
    render(<ForgotPasswordPage />);

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "jane@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    await waitFor(() =>
      expect(screen.getByText("jane@example.com")).toBeInTheDocument()
    );
  });

  it("shows error message when API call fails", async () => {
    (apiClient.post as jest.Mock).mockRejectedValueOnce(new Error("Rate limit exceeded"));
    render(<ForgotPasswordPage />);

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "user@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /send reset link/i }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Rate limit exceeded")
    );
  });
});
