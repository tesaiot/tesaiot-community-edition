// @vitest-environment jsdom
/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Regression guard. Pages that call `useToast().toast` showed nothing: the app
 * mounts only the sonner toaster, and nothing drew the hook's own list.
 */
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { act, cleanup, render } from '@testing-library/react';
import { Toaster } from '@/components/ui/sonner';
import { useToast } from './use-toast';

let toast: ReturnType<typeof useToast>['toast'];
function Page() {
  toast = useToast().toast;
  return <Toaster />;
}

beforeAll(() => {
  // sonner asks for this and jsdom does not have it
  window.matchMedia ??= (query: string) =>
    ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }) as unknown as MediaQueryList;
});
afterEach(cleanup);

describe('useToast', () => {
  it.each([
    [undefined, 'default'],
    ['destructive', 'error'],
    ['warning', 'warning'],
  ] as const)('shows a %s toast through the toaster the app mounts', async (variant, type) => {
    const view = render(<Page />);

    act(() => {
      toast({ title: `Title ${type}`, description: `Details ${type}`, variant });
    });

    const title = await view.findByText(`Title ${type}`);
    expect(view.getByText(`Details ${type}`)).toBeTruthy();
    expect(title.closest('[data-sonner-toast]')?.getAttribute('data-type') ?? 'default').toBe(type);
  });

  it.each([
    ['an object with a message', { message: 'Policy name already used' }, 'Policy name already used'],
    ['a list of errors', [{ loc: ['body'], msg: 'field required' }, 'and another'], 'field required; and another'],
    ['an object without a message', { code: 7 }, '{"code":7}'],
  ])('shows %s as text instead of crashing the page', async (_, value, shown) => {
    const view = render(<Page />);

    act(() => {
      // what a server can put in error.response.data.detail or .error
      toast({ title: 'Error', description: value as unknown as string, variant: 'destructive' });
    });

    expect(await view.findByText(shown)).toBeTruthy();
  });

  it('shows one message when the same id is used again', async () => {
    const view = render(<Page />);

    act(() => {
      toast({ id: 'load', description: 'Could not load' });
      toast({ id: 'load', description: 'Could not load' });
    });

    await view.findByText('Could not load');
    expect(view.getAllByText('Could not load')).toHaveLength(1);
  });

  it('shows a toast that has only a description', async () => {
    const view = render(<Page />);

    act(() => {
      toast({ description: 'Only a description' });
    });

    expect(await view.findByText('Only a description')).toBeTruthy();
  });
});
