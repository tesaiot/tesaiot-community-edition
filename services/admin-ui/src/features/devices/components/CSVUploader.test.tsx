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
import { CSVUploader } from './CSVUploader';

const { post, toast } = vi.hoisted(() => ({ post: vi.fn(), toast: vi.fn() }));
vi.mock('@/services/api/tesaApi', () => ({ tesaApi: { post } }));
vi.mock('@/hooks/use-toast', () => ({ useToast: () => ({ toast }) }));

const csv = 'device_id,name\ntiny-pump,Tiny pump\ntiny-tank,Tiny tank\n';

function upload(container: HTMLElement) {
  const input = container.querySelector('#csv-upload') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File([csv], 'devices.csv')] } });
}

describe('CSVUploader', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(cleanup);

  it('accepts the validation body that tesaApi.post returns, then imports', async () => {
    post.mockResolvedValue({ valid: true, errors: [], warnings: [], device_count: 2, preview: [] });
    const imported = vi.fn();
    const view = render(<CSVUploader onDevicesImported={imported} />);

    upload(view.container);
    await view.findByText('Validation Passed');
    fireEvent.click(view.getByRole('button', { name: /import/i }));

    await waitFor(() => expect(imported).toHaveBeenCalledWith(2));
    expect(post).toHaveBeenLastCalledWith(
      '/devices/bulk-import',
      expect.objectContaining({ file_format: 'csv', csv_content: csv }),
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
