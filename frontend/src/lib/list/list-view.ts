import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'

// The same names as in backend/src/utils/sent_items.py.
export type Filter =
  | 'active' | 'expiring_soon' | 'never_opened' | 'opened_recently' | 'revoked' | 'expired' | 'unsent'
export const MESSAGE_FILTERS: readonly Filter[] = [
  'active', 'expiring_soon', 'never_opened', 'opened_recently', 'revoked', 'expired',
]
// Only transfers can be waiting for their files.
export const TRANSFER_FILTERS: readonly Filter[] = [...MESSAGE_FILTERS, 'unsent']

export const SORTS = ['newest', 'oldest', 'expires_first'] as const
export type Sort = (typeof SORTS)[number]

/** Which part of a list to show. */
export interface ListView {
  page: number
  filter: Filter | null
  sort: Sort
  search: string
}

/** The query of a list request. */
export function listParams({ page, filter, sort, search }: ListView): string {
  return new URLSearchParams({
    page_number: `${page}`,
    sort,
    ...(filter && { filter }),
    ...(search && { search }),
  }).toString()
}

const SEARCH_DELAY_MS = 300

/**
 * The page, filter and order of a list are kept in the address, so that the back button and a
 * reload work. The search text isn't: it can be someone's email address.
 */
export function useListView(filters: readonly Filter[]) {
  const [params, setParams] = useSearchParams()
  const [searchText, setSearchText] = useState('')
  const [search, setSearch] = useState('')

  const view: ListView = {
    page: Math.max(1, Math.trunc(Number(params.get('page'))) || 1),
    // Anyone can edit the address, and Django refuses names it doesn't know.
    filter: filters.find((name) => name === params.get('filter')) ?? null,
    sort: SORTS.find((name) => name === params.get('sort')) ?? 'newest',
    search,
  }

  /** Goes back to the first page, because the others belong to the old view. */
  function change(name: 'filter' | 'sort', value: string | null) {
    const next = new URLSearchParams(params)
    if (value) next.set(name, value)
    else next.delete(name)
    next.delete('page')
    setParams(next, { preventScrollReset: true })
  }

  useEffect(() => {
    const next = searchText.trim()
    if (next === search) return
    // Not a request for every letter.
    const timer = setTimeout(() => {
      setSearch(next)
      if (!params.has('page')) return
      const first = new URLSearchParams(params)
      first.delete('page')
      setParams(first, { replace: true, preventScrollReset: true })
    }, SEARCH_DELAY_MS)
    return () => clearTimeout(timer)
  }, [searchText, search, params, setParams])

  return {
    ...view,
    view,
    filters,
    searchText,
    isNarrowed: view.filter !== null || search !== '',
    setSearchText,
    setFilter: (filter: Filter | null) => change('filter', filter),
    setSort: (sort: Sort) => change('sort', sort === 'newest' ? null : sort),
    setPage: (page: number, { replace = false } = {}) => {
      const next = new URLSearchParams(params)
      if (page > 1) next.set('page', `${page}`)
      else next.delete('page')
      setParams(next, { replace })
    },
    /** Shows everything again, in the same order. */
    clear: () => {
      setSearchText('')
      setSearch('')
      change('filter', null)
    },
  }
}
export type ListState = ReturnType<typeof useListView>
