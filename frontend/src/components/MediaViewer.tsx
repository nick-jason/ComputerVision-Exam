import type { MediaItem } from "../lib/events";
import { Icon } from "./Icon";
import { Modal } from "./Modal";

/** Full-screen snapshot / clip viewer with a download link. */
export function MediaViewer({
  item,
  onChange,
  onClose,
}: {
  item: MediaItem;
  onChange: (item: MediaItem) => void;
  onClose: () => void;
}) {
  return (
    <Modal title={item.title} onClose={onClose}>
      <div className="events-actions viewer-actions">
        <a className="link-btn pill tone tone-green" href={item.url.replace("?stream=1", "")} download>
          <Icon name="download" size={16} />
          Download original
        </a>
      </div>
      {item.kind === "image" ? (
        <img src={item.url} alt={item.title} />
      ) : (
        // New clips are H.264 and play directly. Older ones fail to
        // decode, so retry through the server's converting stream.
        <video
          key={item.url}
          src={item.url}
          controls
          autoPlay
          onError={() => {
            if (!item.url.includes("?stream=1")) onChange({ ...item, url: `${item.url}?stream=1` });
          }}
        />
      )}
    </Modal>
  );
}
