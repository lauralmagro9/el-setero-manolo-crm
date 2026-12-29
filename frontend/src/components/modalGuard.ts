import { createContext, useContext } from 'react'

export const UnsavedContext = createContext<() => void>(() => undefined)

/** Tell the dialog around (if any) that something was changed without typing, so it asks before closing. */
export const useMarkUnsaved = () => useContext(UnsavedContext)
