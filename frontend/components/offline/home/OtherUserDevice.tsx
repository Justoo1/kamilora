"use client";

import type { DeviceProfile } from "@/lib/offline/device";
import { plural } from "./format";
import { RemoveDeviceData } from "./RemoveDeviceData";
import { Section } from "./parts";

/** The device keeps offline data for somebody other than who is signed in. */
export function OtherUserDevice({
  profile,
  waiting,
}: {
  profile: DeviceProfile;
  /** Every change on the device not sent yet, whatever its state. */
  waiting: number;
}) {
  return (
    <Section title="This device is set up for someone else" id="offline-other-user">
      <div className="space-y-3 text-sm text-muted-foreground">
        <p>
          It keeps offline data for <span className="font-medium text-foreground">{profile.userName}</span>.{" "}
          {waiting
            ? `${plural(waiting, "change of theirs is", "changes of theirs are")} waiting to be sent: only ${profile.userName} can send ${waiting === 1 ? "it" : "them"}, by signing in on this device.`
            : "Nothing of theirs is waiting to be sent."}
        </p>
        <p>To set this device up for yourself, remove its data first.</p>
        <RemoveDeviceData unsent={waiting} owner={profile.userName} mine={false} />
      </div>
    </Section>
  );
}
