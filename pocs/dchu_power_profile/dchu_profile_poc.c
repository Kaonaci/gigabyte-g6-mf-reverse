#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt

#include <linux/acpi.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/slab.h>
#include <linux/uuid.h>

static const guid_t insyde_dchu_guid =
	GUID_INIT(0x93f224e4, 0xfbdc, 0x4bbf,
		  0xad, 0xd6, 0xdb, 0x71, 0xbd, 0xc0, 0xaf, 0xad);

struct profile_entry {
	u8 id;
	const char *name;
};

static const struct profile_entry profiles[] = {
	{ 0x00, "Quiet" },
	{ 0x01, "Power Saving" },
	{ 0x02, "Performance" },
	{ 0x03, "Entertainment" },
};

// Evaluates \_SB.DCHU._DSM with a 256-byte zero-padded buffer wrapped in a 1-element Package.
static union acpi_object *dchu_dsm_call(acpi_handle handle,
					u64 command,
					const u8 *in_buf,
					size_t in_len)
{
	u8 payload[256] = { 0 };
	union acpi_object buf_arg;
	union acpi_object pkg_arg;

	if (in_buf != NULL && in_len > 0) {
		if (in_len > sizeof(payload)) {
			in_len = sizeof(payload);
		}
		memcpy(payload, in_buf, in_len);
	}

	buf_arg.type = ACPI_TYPE_BUFFER;
	buf_arg.buffer.length = sizeof(payload);
	buf_arg.buffer.pointer = payload;

	pkg_arg.type = ACPI_TYPE_PACKAGE;
	pkg_arg.package.count = 1;
	pkg_arg.package.elements = &buf_arg;

	return acpi_evaluate_dsm(handle, &insyde_dchu_guid, 0, command, &pkg_arg);
}

// Sends SetDCHU_Data(0x79, [profile, 0x00, 0x00, 0x19]) via _DSM.
static int dchu_set_profile(acpi_handle dchu_handle, u8 profile_id)
{
	u8 req[4] = { profile_id, 0x00, 0x00, 0x19 };
	union acpi_object *obj;

	obj = dchu_dsm_call(dchu_handle, 0x79, req, sizeof(req));
	if (obj == NULL) {
		pr_err("set_profile(0x%02X): _DSM returned NULL\n", profile_id);
		return -EIO;
	}

	if (obj->type == ACPI_TYPE_INTEGER) {
		pr_info("set_profile(0x%02X) -> ret=%llu\n",
			profile_id, obj->integer.value);
	} else {
		pr_info("set_profile(0x%02X) -> obj_type=%u\n",
			profile_id, obj->type);
	}

	ACPI_FREE(obj);
	return 0;
}

// Reads byte 0x0E (one-hot fan/thermal mode mask) from CC30 0x0D buffer.
static int dchu_read_0d_mask(acpi_handle dchu_handle, u8 *mask_out)
{
	union acpi_object *obj;

	obj = dchu_dsm_call(dchu_handle, 0x0D, NULL, 0);
	if (obj == NULL) {
		return -EIO;
	}

	if (obj->type != ACPI_TYPE_BUFFER || obj->buffer.length <= 0x0E) {
		ACPI_FREE(obj);
		return -EINVAL;
	}

	*mask_out = obj->buffer.pointer[0x0E];
	ACPI_FREE(obj);
	return 0;
}

// Reads \_SB.PC00.LPCB.EC.CPCM integer.
static int read_ec_cpcm(u64 *val_out)
{
	unsigned long long val = 0;
	acpi_status status;

	status = acpi_evaluate_integer(NULL, "\\_SB.PC00.LPCB.EC.CPCM", NULL, &val);
	if (ACPI_FAILURE(status)) {
		return -EIO;
	}

	*val_out = val;
	return 0;
}

// Reads EC profile register via \_SB.PC00.LPCB.EC.ECMD([0x02, 0x80, 0xD8, ...]), byte[2].
static int read_ecmd_d8(u8 *val_out)
{
	u8 req[8] = { 0x02, 0x80, 0xD8, 0x00, 0x00, 0x00, 0x00, 0x00 };
	union acpi_object arg;
	struct acpi_object_list arg_list;
	struct acpi_buffer out_buf = { ACPI_ALLOCATE_BUFFER, NULL };
	union acpi_object *res;
	acpi_status status;

	arg.type = ACPI_TYPE_BUFFER;
	arg.buffer.length = sizeof(req);
	arg.buffer.pointer = req;

	arg_list.count = 1;
	arg_list.pointer = &arg;

	status = acpi_evaluate_object(NULL, "\\_SB.PC00.LPCB.EC.ECMD", &arg_list, &out_buf);
	if (ACPI_FAILURE(status)) {
		return -EIO;
	}

	res = out_buf.pointer;
	if (res == NULL || res->type != ACPI_TYPE_BUFFER || res->buffer.length < 3) {
		kfree(out_buf.pointer);
		return -EINVAL;
	}

	*val_out = res->buffer.pointer[2];
	kfree(out_buf.pointer);
	return 0;
}

// Reads element 0 (ODV0) from \_SB.IETM.ODVP package.
static int read_ietm_odv0(u64 *val_out)
{
	struct acpi_buffer out_buf = { ACPI_ALLOCATE_BUFFER, NULL };
	union acpi_object *res;
	acpi_status status;

	status = acpi_evaluate_object(NULL, "\\_SB.IETM.ODVP", NULL, &out_buf);
	if (ACPI_FAILURE(status)) {
		return -EIO;
	}

	res = out_buf.pointer;
	if (res == NULL ||
	    res->type != ACPI_TYPE_PACKAGE ||
	    res->package.count < 1 ||
	    res->package.elements[0].type != ACPI_TYPE_INTEGER) {
		kfree(out_buf.pointer);
		return -EINVAL;
	}

	*val_out = res->package.elements[0].integer.value;
	kfree(out_buf.pointer);
	return 0;
}

// Logs all four profile/thermal state sources in a single line.
static void log_state(acpi_handle dchu_handle, const char *label)
{
	u64 cpcm = 0;
	u64 odv0 = 0;
	u8 d8 = 0;
	u8 mask = 0;
	int rc_cpcm = read_ec_cpcm(&cpcm);
	int rc_d8 = read_ecmd_d8(&d8);
	int rc_odv0 = read_ietm_odv0(&odv0);
	int rc_mask = dchu_read_0d_mask(dchu_handle, &mask);

	pr_info("[%s] CPCM=%lld(rc=%d) | ECMD_D8=0x%02X(rc=%d) | ODV0=%llu(rc=%d) | 0x0D[0x0E]=0x%02X(rc=%d)\n",
		label,
		(long long)cpcm, rc_cpcm,
		d8, rc_d8,
		odv0, rc_odv0,
		mask, rc_mask);
}

static int __init dchu_profile_poc_init(void)
{
	acpi_handle dchu_handle = NULL;
	acpi_status status;
	u64 initial_cpcm = 0;
	int has_initial;
	size_t i;

	status = acpi_get_handle(NULL, "\\_SB.DCHU", &dchu_handle);
	if (ACPI_FAILURE(status)) {
		pr_err("Failed to get \\_SB.DCHU handle\n");
		return -ENODEV;
	}

	has_initial = (read_ec_cpcm(&initial_cpcm) == 0);
	log_state(dchu_handle, "Initial");

	for (i = 0; i < ARRAY_SIZE(profiles); i++) {
		dchu_set_profile(dchu_handle, profiles[i].id);
		msleep(500);
		log_state(dchu_handle, profiles[i].name);
	}

	if (has_initial && initial_cpcm <= 0x03) {
		dchu_set_profile(dchu_handle, (u8)initial_cpcm);
		msleep(300);
		log_state(dchu_handle, "Restored");
	}

	return 0;
}

static void __exit dchu_profile_poc_exit(void)
{
	pr_info("Unloaded\n");
}

module_init(dchu_profile_poc_init);
module_exit(dchu_profile_poc_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Gigabyte G6 MF DCHU power profile getter PoC");