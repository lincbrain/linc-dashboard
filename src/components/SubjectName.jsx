import { internalIdOf } from "./data";
import { useHoverTip } from "./HoverTip";
import styles from "./SubjectName.module.css";

// For a subject with a published identifier, the props that show its internal one on hover, e.g.
// "Internal ID: I58" for Hb0, and that tooltip
export function useInternalIdTip(subject) {
  const internal = internalIdOf(subject);
  return useHoverTip(internal && `Internal ID: ${internal}`);
}

// A subject; one with a published identifier is underlined and shows its internal one on hover
export default function SubjectName({ subject }) {
  const [tipProps, tip] = useInternalIdTip(subject);
  return (
    <>
      <span className={internalIdOf(subject) ? styles.hasInternalId : undefined} {...tipProps}>
        {subject}
      </span>
      {tip}
    </>
  );
}
