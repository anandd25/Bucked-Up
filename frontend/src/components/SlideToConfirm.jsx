import React, { useRef, useState } from "react";
import { Check, ChevronsRight } from "lucide-react";

const HANDLE = 44;
const PAD = 3;

/**
 * Drag the handle to the end to confirm. Used where a click is too easy: approving changes to your data.
 * Keyboard and screen-reader users can press Enter or Space on the handle instead. Letting go early springs it back.
 */
export default function SlideToConfirm({ label = "Slide to approve", doneLabel = "Approved", onConfirm, disabled = false, busy = false }) {
  const track = useRef(null);
  const start = useRef({ x: 0, from: 0, max: 0 });
  const [x, setX] = useState(0);
  const [drag, setDrag] = useState(false);
  const [done, setDone] = useState(false);
  const off = disabled || busy || done;

  const max = () => Math.max(0, (track.current?.clientWidth || 0) - HANDLE - PAD * 2);

  const finish = () => {
    if (done) return;
    setDone(true);
    setX(max());
    Promise.resolve(onConfirm?.()).finally(() =>
      setTimeout(() => {
        setDone(false);
        setX(0);
      }, 900)
    );
  };

  const down = (e) => {
    if (off) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    start.current = { x: e.clientX, from: x, max: max() };
    setDrag(true);
  };
  const move = (e) => {
    if (!drag) return;
    setX(Math.min(start.current.max, Math.max(0, start.current.from + e.clientX - start.current.x)));
  };
  const up = () => {
    if (!drag) return;
    setDrag(false);
    if (x >= start.current.max * 0.88 && start.current.max > 0) finish();
    else setX(0);
  };
  const key = (e) => {
    if (off) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      finish();
    }
  };

  const pct = max() ? (x / max()) * 100 : 0;
  return (
    <div ref={track} className={`slide${off ? " is-off" : ""}${done ? " is-done" : ""}`}>
      <div className="slide-fill" style={{ width: x + HANDLE + PAD }} />
      <span className="slide-label" style={{ opacity: Math.max(0, 1 - pct / 60) }}>{busy ? "Working…" : label}</span>
      {done && <span className="slide-label slide-done">{doneLabel}</span>}
      <button
        type="button"
        className="slide-handle"
        aria-label={`${label}. Press Enter to confirm.`}
        disabled={off && !done}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
        onKeyDown={key}
        style={{ transform: `translateX(${x}px)`, transition: drag ? "none" : "transform .45s cubic-bezier(.34, 1.56, .64, 1)" }}
      >
        {done ? <Check size={18} strokeWidth={2.4} /> : <ChevronsRight size={18} strokeWidth={2.2} />}
      </button>
    </div>
  );
}
