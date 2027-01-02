const operatingHour = 3_600_000;

// This timeline is the recorded operating history. The feed receipt has its own wall-clock timestamp.
export function liveRecordedTime(frame: { at: number; hour: number }, hour: number) {
  return frame.at + (hour - frame.hour) * operatingHour;
}

export function liveDeadline(due: number, hour: number) {
  const remaining = due - hour;
  if (remaining === 0) return 'Due now';
  return remaining > 0 ? `Due in ${remaining} operating h` : 'Overdue';
}
