import { SearchIcon } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { filterLabel } from '@/lib/list/filter-labels'
import { SORTS, type Filter, type ListState, type Sort } from '@/lib/list/list-view'
import type { Noun } from '@/lib/access/use-access'

const SORT_LABELS: Record<Sort, string> = {
  newest: 'Newest first',
  oldest: 'Oldest first',
  expires_first: 'Expires first',
}
// Radix doesn't allow an empty value.
const ALL = 'all'

/** Search, filter and order of a list. */
export function ListControls({ list, noun }: { list: ListState; noun: Noun }) {
  return (
    <div role="search" className="grid grid-cols-2 gap-3 sm:flex">
      <div className="relative col-span-2 flex-1">
        <SearchIcon className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          type="search"
          aria-label={`Search ${noun}s`}
          placeholder={noun === 'message' ? 'Search titles and recipients' : 'Search files and recipients'}
          maxLength={200}
          autoComplete="off"
          className="h-11 bg-card pl-10"
          value={list.searchText}
          onChange={(event) => list.setSearchText(event.target.value)}
        />
      </div>
      <Select value={list.filter ?? ALL} onValueChange={(value) => list.setFilter(value === ALL ? null : (value as Filter))}>
        <SelectTrigger aria-label="Show" className="w-full bg-card data-[size=default]:h-11 sm:w-60"><SelectValue /></SelectTrigger>
        <SelectContent position="popper">
          <SelectItem value={ALL}>All {noun}s</SelectItem>
          {list.filters.map((filter) => <SelectItem key={filter} value={filter}>{filterLabel(filter, noun)}</SelectItem>)}
        </SelectContent>
      </Select>
      <Select value={list.sort} onValueChange={(value) => list.setSort(value as Sort)}>
        <SelectTrigger aria-label="Order" className="w-full bg-card data-[size=default]:h-11 sm:w-40"><SelectValue /></SelectTrigger>
        <SelectContent position="popper">
          {SORTS.map((sort) => <SelectItem key={sort} value={sort}>{SORT_LABELS[sort]}</SelectItem>)}
        </SelectContent>
      </Select>
    </div>
  )
}
