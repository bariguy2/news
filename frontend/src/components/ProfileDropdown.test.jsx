import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { authClient } from '../auth.js'
import ProfileDropdown from './ProfileDropdown.jsx'

vi.mock('../auth.js', () => ({ authClient: { auth: { signOut: vi.fn() } } }))

it('offers sign-out only for accounts and allows retry after failure', async () => {
  const { rerender } = render(<MemoryRouter><ProfileDropdown /></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Profile' }))
  expect(screen.queryByRole('button', { name: 'Sign Out' })).toBeNull()
  rerender(<MemoryRouter><ProfileDropdown user={{ id: 'reader' }} /></MemoryRouter>)
  authClient.auth.signOut.mockResolvedValueOnce({ error: new Error() })
  fireEvent.click(screen.getByRole('button', { name: 'Sign Out' }))
  expect(authClient.auth.signOut).toHaveBeenCalledWith({ scope: 'local' })
  expect(await screen.findByRole('alert')).toHaveTextContent(/Could not sign out/)
  expect(screen.getByRole('button', { name: 'Sign Out' })).toBeEnabled()
})
