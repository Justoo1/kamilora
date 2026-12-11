import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ActivatePage from "@/app/(auth)/activate/page";

const mockReplace = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ replace: mockReplace })),
  useSearchParams: jest.fn(() => ({
    get: (key: string) => {
      if (key === "token") return "activation-token-abc";
      if (key === "temp") return "";
      return null;
    },
  })),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    post: jest.fn(),
  },
}));

import { apiClient } from "@/lib/api-client";

afterEach(() => jest.clearAllMocks());

const VALID_PASSWORD = "Password123!";
const TEMP_PASSWORD = "TempPass123";

describe("ActivatePage", () => {
  it("renders the heading and all three password fields", () => {
    render(<ActivatePage />);
    expect(screen.getByRole("heading", { name: /activate account/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/temporary password/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^new password$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/confirm new password/i)).toBeInTheDocument();
  });

  it("renders the Activate Account submit button", () => {
    render(<ActivatePage />);
    expect(screen.getByRole("button", { name: /activate account/i })).toBeInTheDocument();
  });

  it("disables submit when fields are empty", () => {
    render(<ActivatePage />);
    expect(screen.getByRole("button", { name: /activate account/i })).toBeDisabled();
  });

  it("shows password complexity rules when typing in new password", () => {
    render(<ActivatePage />);
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: "abc" },
    });
    expect(screen.getByText(/at least 12 characters/i)).toBeInTheDocument();
    expect(screen.getByText(/one number/i)).toBeInTheDocument();
  });

  it("keeps submit disabled for a password shorter than 12 characters", () => {
    // The API refuses anything under 12; the page used to accept 8.
    render(<ActivatePage />);
    fireEvent.change(screen.getByLabelText(/temporary password/i), {
      target: { value: TEMP_PASSWORD },
    });
    for (const label of [/^new password$/i, /confirm new password/i]) {
      fireEvent.change(screen.getByLabelText(label), { target: { value: "Password1!" } });
    }
    expect(screen.getByRole("button", { name: /activate account/i })).toBeDisabled();
  });

  it("shows mismatch error when new passwords differ", () => {
    render(<ActivatePage />);
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm new password/i), {
      target: { value: "Different1!" },
    });
    expect(screen.getByText(/passwords do not match/i)).toBeInTheDocument();
  });

  it("keeps submit disabled when new passwords do not match", () => {
    render(<ActivatePage />);
    fireEvent.change(screen.getByLabelText(/temporary password/i), {
      target: { value: TEMP_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm new password/i), {
      target: { value: "Different1!" },
    });
    expect(screen.getByRole("button", { name: /activate account/i })).toBeDisabled();
  });

  it("calls activate API with token, temp password, and new password", async () => {
    (apiClient.post as jest.Mock).mockResolvedValueOnce({});
    render(<ActivatePage />);

    fireEvent.change(screen.getByLabelText(/temporary password/i), {
      target: { value: TEMP_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.click(screen.getByRole("button", { name: /activate account/i }));

    await waitFor(() =>
      expect(screen.getByText(/account activated/i)).toBeInTheDocument()
    );
    expect(apiClient.post).toHaveBeenCalledWith(
      "/auth/activate",
      { token: "activation-token-abc", temp_password: TEMP_PASSWORD, new_password: VALID_PASSWORD },
      { skipAuth: true }
    );
  });

  it("shows redirect message in success state", async () => {
    (apiClient.post as jest.Mock).mockResolvedValueOnce({});
    render(<ActivatePage />);

    fireEvent.change(screen.getByLabelText(/temporary password/i), {
      target: { value: TEMP_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.click(screen.getByRole("button", { name: /activate account/i }));

    await waitFor(() =>
      expect(screen.getByText(/redirecting to sign in/i)).toBeInTheDocument()
    );
  });

  it("shows error message when activation fails", async () => {
    (apiClient.post as jest.Mock).mockRejectedValueOnce(
      new Error("Invalid or expired activation link")
    );
    render(<ActivatePage />);

    fireEvent.change(screen.getByLabelText(/temporary password/i), {
      target: { value: TEMP_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/^new password$/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.change(screen.getByLabelText(/confirm new password/i), {
      target: { value: VALID_PASSWORD },
    });
    fireEvent.click(screen.getByRole("button", { name: /activate account/i }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Invalid or expired activation link")
    );
  });
});
