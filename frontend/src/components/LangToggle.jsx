/**
 * Which language the transcript is showing, and the control for changing it.
 *
 * Deliberately a label rather than a segmented switch: the transcript itself
 * is clickable, so this mostly has to *report* state. It stays clickable too,
 * because on touch there is no hover and no cursor to hint with.
 */

const NEXT = { original: "translated", translated: "original" };
const NAME = { original: "As spoken", translated: "English" };

export default function LangToggle({ mode, onChange }) {
  return (
    <button
      type="button"
      onClick={() => onChange(NEXT[mode])}
      title={`Showing ${NAME[mode]} — click to switch`}
      className="flex items-center gap-1 rounded-md px-1.5 py-0.5 font-medium text-gray-500 hover:bg-gray-100 hover:text-gray-800"
    >
      {NAME[mode]}
      <span aria-hidden="true" className="text-gray-400">⇄</span>
    </button>
  );
}
