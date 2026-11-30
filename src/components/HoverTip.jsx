import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { keepInside } from "./popover";
import styles from "./HoverTip.module.css";

const MARGIN = 8;
const GAP = 6;

// A tooltip that shows as soon as the mouse is over an element, unlike a title, which shows after a delay.
// Returns the props for the element (none without `text`) and the tooltip, rendered in the page's body so
// that nothing clips it.
export function useHoverTip(text) {
  // The element's box while the mouse is over it
  const [anchor, setAnchor] = useState(null);
  const tipRef = useRef(null);
  const id = useId();

  // Above the element, or below it at the top of the window, and on screen
  useLayoutEffect(() => {
    const tip = tipRef.current;
    if (!anchor || !tip) return;
    const above = anchor.top - GAP - tip.offsetHeight;
    tip.style.top = `${above < MARGIN ? anchor.bottom + GAP : above}px`;
    tip.style.left = `${anchor.left + anchor.width / 2 - tip.offsetWidth / 2}px`;
    keepInside(tip, MARGIN, document.documentElement.clientWidth - MARGIN);
  }, [anchor]);

  // Hidden on any scroll, which would move the element away from it
  useEffect(() => {
    if (!anchor) return undefined;
    const hide = () => setAnchor(null);
    window.addEventListener("scroll", hide, true);
    return () => window.removeEventListener("scroll", hide, true);
  }, [anchor]);

  if (!text) return [{}, null];
  const props = {
    "aria-describedby": anchor ? id : undefined,
    onPointerEnter: (event) => event.pointerType === "mouse" && setAnchor(event.currentTarget.getBoundingClientRect()),
    onPointerLeave: () => setAnchor(null),
  };
  const tip =
    anchor &&
    createPortal(
      <span role="tooltip" id={id} ref={tipRef} className={styles.tip}>
        {text}
      </span>,
      document.body,
    );
  return [props, tip];
}
