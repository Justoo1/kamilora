/**
 * A sent message must never come back as a draft. The draft is saved to the
 * server 1.5 s after typing stops, and posting a message clears it; a save
 * still in flight when Enter is pressed used to land after the clear and
 * resurrect the sent text.
 */
import { act, fireEvent, render, screen } from "@/test-utils";

import { Composer } from "@/app/(dashboard)/synapse/components/conversation/Composer";
import { saveDraft } from "@/lib/synapse";

jest.mock("@/lib/synapse", () => ({
  ...jest.requireActual("@/lib/synapse"),
  saveDraft: jest.fn(),
  uploadAttachment: jest.fn(),
}));
jest.mock("@/app/(dashboard)/synapse/components/conversation/useTyping", () => ({
  useTypingSignal: () => () => {},
}));

const saveDraftMock = saveDraft as jest.MockedFunction<typeof saveDraft>;

describe("Composer draft vs send", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    saveDraftMock.mockReset();
  });
  afterEach(() => jest.useRealTimers());

  it("waits for an in-flight draft save before sending, and saves nothing after", async () => {
    const order: string[] = [];
    let finishSave: () => void = () => {};
    saveDraftMock.mockImplementation(
      (_id, body) =>
        new Promise<void>((resolve) => {
          finishSave = () => {
            order.push(`draft:${body}`);
            resolve();
          };
        }),
    );
    const onSend = jest.fn(async (body: string) => {
      order.push(`send:${body}`);
    });

    render(
      <Composer channelId="c1" placeholder="Message" onSend={onSend} error={null} persistDraft />,
    );
    const box = screen.getByPlaceholderText("Message");
    fireEvent.change(box, { target: { value: "Hi" } });
    await act(async () => {
      jest.advanceTimersByTime(1600); // the debounced draft save starts (its turn on the chain)…
    });
    expect(saveDraftMock).toHaveBeenCalledWith("c1", "Hi");

    fireEvent.keyDown(box, { key: "Enter" }); // …and Enter is pressed while it's in flight
    await act(async () => {});
    expect(onSend).not.toHaveBeenCalled(); // the send waits for the save

    await act(async () => finishSave());
    expect(order).toEqual(["draft:Hi", "send:Hi"]); // the post's clear comes last

    act(() => {
      jest.advanceTimersByTime(5000);
    });
    expect(saveDraftMock).toHaveBeenCalledTimes(1); // nothing re-saves the sent text
    expect((box as HTMLTextAreaElement).value).toBe("");
  });

  it("drops a draft save that hasn't started yet when Enter is pressed", async () => {
    saveDraftMock.mockResolvedValue(undefined);
    const onSend = jest.fn(async () => {});
    render(
      <Composer channelId="c1" placeholder="Message" onSend={onSend} error={null} persistDraft />,
    );
    const box = screen.getByPlaceholderText("Message");
    fireEvent.change(box, { target: { value: "Quick" } });
    fireEvent.keyDown(box, { key: "Enter" }); // well inside the 1.5 s debounce
    await act(async () => {});
    act(() => {
      jest.advanceTimersByTime(5000);
    });
    expect(onSend).toHaveBeenCalledTimes(1);
    expect(saveDraftMock).not.toHaveBeenCalled();
  });
});
