/** What to tell someone about the private key in a downloaded file, from the server's headers. */
export const privateKeyNotice = (headers: Headers): string => {
  if (headers.get('X-Key-Encrypted') === 'true') {
    return 'The private key in this file is encrypted to the device public key.';
  }
  if (headers.get('X-Contains-Private-Key') === 'true') {
    return 'This file contains the device private key. Keep it private.';
  }
  return '';
};
