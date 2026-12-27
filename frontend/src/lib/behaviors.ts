export function behaviorLabel(behavior: string): string {
  return behavior
    .split("+")
    .map((part) => part.replace(/_/g, " "))
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" + ");
}
