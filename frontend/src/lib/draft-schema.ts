import StarterKit from '@tiptap/starter-kit'
import Highlight from '@tiptap/extension-highlight'
import Image from '@tiptap/extension-image'
import { TableKit } from '@tiptap/extension-table'

/** What a draft can hold. The editor and the paste tests read HTML through the same list. */
export const draftExtensions = () => [
  StarterKit.configure({
    heading: { levels: [1, 2, 3, 4, 5, 6] },
    // A click in the draft places the cursor; the link tool opens the address. Exports carry the address and nothing else.
    link: { openOnClick: false, HTMLAttributes: { target: null, rel: null } },
  }),
  // One highlighter, in the brand's yellow: a mark for the writer, not a palette.
  Highlight,
  // By address only: a pasted article keeps its images, and nothing is uploaded or stored here.
  Image,
  // Columns share the width evenly: a draft is text, not a layout.
  TableKit.configure({ table: { resizable: false } }),
]
