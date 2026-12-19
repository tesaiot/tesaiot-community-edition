// @vitest-environment jsdom
/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Regression guard. `tesaApi.post` returns the response body, not an axios
 * response. Reading `.data` from it again made every CSV file fail validation
 * with "Failed to validate CSV", so no device could be imported.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react';
import { Toaster } from '@/components/ui/sonner';
import { CSVUploader } from './CSVUploader';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('@/services/api/tesaApi', () => ({ tesaApi: { post } }));

const csv = 'device_id,name\ntiny-pump,Tiny pump\ntiny-tank,Tiny tank\n';

// sonner asks for this and jsdom does not have it
window.matchMedia ??= (query: string) =>
  ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }) as unknown as MediaQueryList;

const renderInApp = (imported: (count: number) => void) =>
  render(
    <>
      <CSVUploader onDevicesImported={imported} />
      <Toaster />
    </>,
  );

function upload(container: HTMLElement) {
  const input = container.querySelector('#csv-upload') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File([csv], 'devices.csv')] } });
}

describe('CSVUploader', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(cleanup);

  it('accepts the validation body that tesaApi.post returns, then imports', async () => {
    post
      .mockResolvedValueOnce({ valid: true, errors: [], warnings: [], device_count: 2, preview: [] })
      .mockResolvedValueOnce({ created_count: 2, failed_count: 0, failed_devices: [] });
    const imported = vi.fn();
    const view = renderInApp(imported);

    upload(view.container);
    await view.findByText('Validation Passed');
    fireEvent.click(view.getByRole('button', { name: /import/i }));

    await waitFor(() => expect(imported).toHaveBeenCalledWith(2));
    expect(post).toHaveBeenLastCalledWith(
      '/devices/bulk-import',
      expect.objectContaining({ file_format: 'csv', csv_content: csv }),
    );
  });

  it('reports what was created and lists what was not', async () => {
    const reason = 'A device with this ID already exists';
    post
      .mockResolvedValueOnce({ valid: true, errors: [], warnings: [], device_count: 2, preview: [] })
      .mockResolvedValueOnce({ created_count: 1, failed_count: 1, failed_devices: [{ device_id: 'tiny-tank', error: reason }] });
    const imported = vi.fn();
    const view = renderInApp(imported);

    upload(view.container);
    await view.findByText('Validation Passed');
    fireEvent.click(view.getByRole('button', { name: /import/i }));

    await view.findByText(`tiny-tank: ${reason}`);
    expect(imported).toHaveBeenCalledWith(1);
    // through the toaster the app mounts, so a toast nobody can see fails here
    expect(await view.findByText('1 of 2 devices created')).toBeTruthy();
    expect(post).toHaveBeenLastCalledWith(
      '/devices/bulk-import',
      expect.objectContaining({ options: expect.objectContaining({ skip_duplicates: false }) }),
    );
  });

  it('lists the errors of a file the API refuses', async () => {
    post.mockResolvedValue({ valid: false, errors: ['Row 2: missing name'], warnings: [], device_count: 0, preview: [] });
    const view = render(<CSVUploader />);

    upload(view.container);

    await view.findByText('Row 2: missing name');
    expect(view.getByText('Validation Failed')).toBeTruthy();
  });
});
