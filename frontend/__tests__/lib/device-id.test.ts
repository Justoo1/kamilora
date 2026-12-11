import { getDeviceId } from "@/lib/device-id";

function clearStoredDeviceId() {
  localStorage.removeItem("kamilora_device_id");
  document.cookie = "kamilora_device_id=; path=/; max-age=0";
}

afterEach(() => {
  clearStoredDeviceId();
});

describe("getDeviceId", () => {
  it("persists the same id across repeated calls", () => {
    const first = getDeviceId();
    const second = getDeviceId();
    expect(second).toBe(first);
    expect(localStorage.getItem("kamilora_device_id")).toBe(first);
  });

  it("generates a new id once localStorage is cleared", () => {
    const first = getDeviceId();
    clearStoredDeviceId();
    const second = getDeviceId();
    expect(second).not.toBe(first);
  });

  it("mirrors the id into a readable cookie", () => {
    const id = getDeviceId();
    expect(document.cookie).toMatch(new RegExp(`kamilora_device_id=${id}`));
  });
});
