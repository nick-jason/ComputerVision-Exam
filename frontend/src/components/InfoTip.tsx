import { Icon } from "./Icon";

/** Small "i" next to a title; hovering, tapping or focusing it explains the title. Line breaks in `text` are kept. */
export function InfoTip({ label, text }: { label: string; text: string }) {
  return (
    <button type="button" className="info-tip" data-tooltip={text} aria-label={`${label}: ${text}`}>
      <Icon name="info" size={14} />
    </button>
  );
}
