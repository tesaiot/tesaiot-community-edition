/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 */

/** Text for HTML. */
export function escapeHtml(value: unknown): string {
  return String(value ?? '').replace(/[&<>"'`]/g, (ch) => {
    switch (ch) {
      case '&':
        return '&amp;';
      case '<':
        return '&lt;';
      case '>':
        return '&gt;';
      case '"':
        return '&quot;';
      case "'":
        return '&#39;';
      default:
        return '&#96;';
    }
  });
}

export interface WidgetContentInput {
  widget: { id: string; type: string; title: string; fieldKey?: string; deviceId?: string };
  template: { color: string; description: string };
  /** Display name of the chosen device, if any. */
  deviceName?: string;
  /** Returns the (static) icon markup for a given class list. */
  icon: (className: string) => string;
}

/** Markup for one dashboard widget. */
export function buildWidgetContent({ widget, template, deviceName, icon }: WidgetContentInput): string {
  const color = escapeHtml(template.color);
  const hasDevice = deviceName !== undefined;

  return `
      <div class="bg-white border rounded-lg shadow-sm h-full flex flex-col" data-widget-type="${escapeHtml(widget.type)}" data-widget-title="${escapeHtml(widget.title)}">
        <div class="widget-header flex items-center justify-between p-3 border-b cursor-move">
          <div class="flex items-center gap-2">
            <div class="p-1.5 rounded ${color} flex items-center justify-center">
              ${icon('w-4 h-4 text-white')}
            </div>
            <h4 class="font-medium text-sm">${escapeHtml(widget.title)}</h4>
          </div>
          <div class="flex items-center gap-1">
            <button class="widget-settings text-gray-500 hover:text-gray-700 p-1 rounded hover:bg-gray-100" data-widget-id="${escapeHtml(widget.id)}" title="Configure Widget">
              <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z"></path>
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"></path>
              </svg>
            </button>
            <button class="remove-widget text-red-500 hover:text-red-700 p-1 rounded hover:bg-red-50" data-widget-id="${escapeHtml(widget.id)}" title="Remove Widget">
              <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"></path>
              </svg>
            </button>
          </div>
        </div>
        <div class="flex-1 p-4">
          <div class="h-full flex flex-col items-center justify-center">
            <div class="text-center">
              <div class="p-3 rounded ${color} mb-3 inline-flex items-center justify-center">
                ${icon('w-10 h-10 text-white')}
              </div>
              ${hasDevice ? `
                <p class="text-sm font-medium text-gray-900">${escapeHtml(deviceName)}</p>
                <p class="text-xs text-gray-500 mt-1">${escapeHtml(widget.fieldKey || 'No field selected')}</p>
                <div class="mt-3">
                  <p class="text-2xl font-bold text-gray-900">--</p>
                  <p class="text-xs text-gray-500">Waiting for data...</p>
                </div>
              ` : `
                <p class="text-sm text-gray-500">${escapeHtml(template.description)}</p>
                <p class="text-xs text-gray-400 mt-2">Click settings to configure</p>
              `}
            </div>
          </div>
        </div>
        <div class="absolute bottom-0 right-0 p-1">
          <svg class="w-4 h-4 text-gray-400 opacity-50" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 8V4m0 0h4M4 4l5 5m11-1V4m0 0h-4m4 0l-5 5M4 16v4m0 0h4m-4 0l5-5m11 5v-4m0 4h-4m4 0l-5-5"></path>
          </svg>
        </div>
      </div>
    `;
}
