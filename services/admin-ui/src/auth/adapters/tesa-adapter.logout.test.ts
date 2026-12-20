// @vitest-environment jsdom
import axios, { AxiosError } from 'axios';
import { toast } from 'sonner';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TesaAdapter } from './tesa-adapter';

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));

const failed = (status?: number) =>
  new AxiosError('failed', undefined, undefined, undefined,
    status ? ({ status, data: {}, headers: {}, config: {}, statusText: '' } as never) : undefined);

describe('TesaAdapter.logout', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.mocked(toast.error).mockClear();
    localStorage.clear();
  });

  it.each([
    ['the server could not record it', 503],
    ['the server does not answer', undefined],
  ])('says so when %s, and still clears this browser', async (_, status) => {
    localStorage.setItem('jwt_token', 'kept');
    vi.spyOn(axios, 'post').mockRejectedValue(failed(status));
    await TesaAdapter.logout();
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem('jwt_token')).toBeNull();
  });

  it('says nothing when it worked', async () => {
    vi.spyOn(axios, 'post').mockResolvedValue({ status: 200 });
    await TesaAdapter.logout();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('says nothing when the token had already stopped working', async () => {
    vi.spyOn(axios, 'post').mockRejectedValue(failed(401));
    await TesaAdapter.logout();
    expect(toast.error).not.toHaveBeenCalled();
  });
});
