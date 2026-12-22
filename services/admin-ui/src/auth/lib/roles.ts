/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Which roles the screens offer an action to. The server decides; these lists
 * only keep a control away from an account that would be refused.
 */

const ADMINISTRATORS = ['platform_admin', 'super_admin', 'organization_admin', 'org_admin', 'admin'];
const DEVICE_OPERATORS = [...ADMINISTRATORS, 'manager', 'org_user'];

/** Organization-wide settings and keys. */
export const isAdministrator = (role?: string) => ADMINISTRATORS.includes(role || '');

/** Day-to-day device actions, such as renewing a device's credentials. */
export const mayOperateDevices = (role?: string) => DEVICE_OPERATORS.includes(role || '');
