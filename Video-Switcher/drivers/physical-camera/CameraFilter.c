#include <ntddk.h>
#include <wdmsec.h>
#include <windef.h>
#ifndef CDECL
#define CDECL
#endif
#include <ks.h>
#include <ksmedia.h>

#define CAMERA_TAG 'mCvS'
#define CAMERA_MAX_WIDTH 1920
#define CAMERA_MAX_HEIGHT 1080
#define CAMERA_MAX_FRAME (CAMERA_MAX_WIDTH * CAMERA_MAX_HEIGHT * 2)
#define CAMERA_GET_FORMAT CTL_CODE(FILE_DEVICE_UNKNOWN, 0x800, METHOD_BUFFERED, FILE_WRITE_DATA)
#define CAMERA_PUBLISH CTL_CODE(FILE_DEVICE_UNKNOWN, 0x801, METHOD_BUFFERED, FILE_WRITE_DATA)
#define CAMERA_YUY2 0x32595559
#define CAMERA_MJPG 0x47504a4d
#define CAMERA_SOURCE_MODE CTL_CODE(FILE_DEVICE_UNKNOWN, 0x802, METHOD_BUFFERED, FILE_WRITE_DATA)
#define CAMERA_GET_SOURCE CTL_CODE(FILE_DEVICE_UNKNOWN, 0x803, METHOD_BUFFERED, FILE_WRITE_DATA)
#define CAMERA_FRESHNESS (10ull * 1000 * 1000)

typedef struct {
    ULONG Width;
    ULONG Height;
    ULONG Format;
    ULONG Replaced;
    ULONG SourceSize;
    ULONG SourceSequence;
} CAMERA_STATUS;

typedef struct {
    ULONG Width;
    ULONG Height;
    ULONG Format;
    UCHAR Pixels[ANYSIZE_ARRAY];
} CAMERA_INPUT;

typedef struct {
    volatile LONG References;
    ULONGLONG Published;
    ULONG Width;
    ULONG Height;
    ULONG Format;
    ULONG Length;
    UCHAR Pixels[ANYSIZE_ARRAY];
} CAMERA_FRAME;

typedef struct {
    LIST_ENTRY Link;
    PFILE_OBJECT File;
    ULONG Width;
    ULONG Height;
    ULONG Format;
} CAMERA_PIN;

typedef struct {
    PDEVICE_OBJECT Lower;
    IO_REMOVE_LOCK RemoveLock;
    LIST_ENTRY Pins;
} CAMERA_DEVICE;

static const GUID ControlClass = {
    0x51b81115, 0x671f, 0x4316, {0xa4, 0xd4, 0x61, 0xde, 0xa2, 0xca, 0x65, 0x4b}
};
static const GUID VideoMajor = {
    0x73646976, 0, 0x0010, {0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71}
};
static const GUID Yuy2Subtype = {
    CAMERA_YUY2, 0, 0x0010, {0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71}
};
static const GUID MjpgSubtype = {
    CAMERA_MJPG, 0, 0x0010, {0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71}
};
static const GUID VideoInfo = {
    0x05589f80, 0xc356, 0x11ce, {0xbf, 0x01, 0, 0xaa, 0, 0x55, 0x59, 0x5a}
};
static const GUID VideoInfo2 = {
    0xf72a76a0, 0xeb0a, 0x11d0, {0xac, 0xe4, 0, 0, 0xc0, 0xcc, 0x16, 0xba}
};

static UNICODE_STRING ControlLink = RTL_CONSTANT_STRING(L"\\DosDevices\\Global\\VideoSwitcherCameraFrames");
static PDEVICE_OBJECT ControlDevice;
static KSPIN_LOCK FrameLock;
static CAMERA_FRAME *PublishedFrame;
static CAMERA_STATUS CaptureStatus;
static CAMERA_FRAME *OriginalFrame;
static BOOLEAN RecordSource;
static ULONG SourceEpoch;

DRIVER_INITIALIZE DriverEntry;
DRIVER_ADD_DEVICE CameraAdd;
DRIVER_DISPATCH CameraDispatch;
DRIVER_UNLOAD CameraUnload;
IO_COMPLETION_ROUTINE CameraComplete;

static VOID
ReleaseFrame(CAMERA_FRAME *frame)
{
    if (frame && InterlockedDecrement(&frame->References) == 0) {
        ExFreePoolWithTag(frame, CAMERA_TAG);
    }
}

static VOID
SetFrame(CAMERA_FRAME *frame)
{
    KIRQL irql;
    KeAcquireSpinLock(&FrameLock, &irql);
    CAMERA_FRAME *old = PublishedFrame;
    PublishedFrame = frame;
    KeReleaseSpinLock(&FrameLock, irql);
    ReleaseFrame(old);
}

static VOID
SetSourceMode(BOOLEAN enabled)
{
    KIRQL irql;
    KeAcquireSpinLock(&FrameLock, &irql);
    CAMERA_FRAME *old = OriginalFrame;
    OriginalFrame = NULL;
    RecordSource = enabled;
    SourceEpoch++;
    CaptureStatus.SourceSize = 0;
    KeReleaseSpinLock(&FrameLock, irql);
    ReleaseFrame(old);
}

static NTSTATUS
Finish(PIRP irp, NTSTATUS status, ULONG bytes)
{
    irp->IoStatus.Status = status;
    irp->IoStatus.Information = bytes;
    IoCompleteRequest(irp, IO_NO_INCREMENT);
    return status;
}

static ULONG
Yuy2Bytes(ULONG width, ULONG height)
{
    if (width == 0 || (width & 1) || width > CAMERA_MAX_WIDTH ||
        height == 0 || height > CAMERA_MAX_HEIGHT) {
        return 0;
    }
    return width * height * 2;
}

static NTSTATUS
ControlDispatch(PIRP irp, PIO_STACK_LOCATION stack)
{
    if (stack->MajorFunction == IRP_MJ_CLEANUP) {
        SetFrame(NULL);
        SetSourceMode(FALSE);
        return Finish(irp, STATUS_SUCCESS, 0);
    }
    if (stack->MajorFunction == IRP_MJ_CREATE || stack->MajorFunction == IRP_MJ_CLOSE) {
        return Finish(irp, STATUS_SUCCESS, 0);
    }
    if (stack->MajorFunction != IRP_MJ_DEVICE_CONTROL) {
        return Finish(irp, STATUS_INVALID_DEVICE_REQUEST, 0);
    }

    PVOID buffer = irp->AssociatedIrp.SystemBuffer;
    ULONG length = stack->Parameters.DeviceIoControl.InputBufferLength;
    switch (stack->Parameters.DeviceIoControl.IoControlCode) {
    case CAMERA_SOURCE_MODE:
        if (!buffer || length != sizeof(UCHAR)) {
            return Finish(irp, STATUS_INVALID_PARAMETER, 0);
        }
        SetSourceMode(*(const UCHAR *)buffer != 0);
        return Finish(irp, STATUS_SUCCESS, 0);
    case CAMERA_GET_SOURCE: {
        KIRQL irql;
        KeAcquireSpinLock(&FrameLock, &irql);
        CAMERA_FRAME *frame = OriginalFrame;
        if (frame) {
            InterlockedIncrement(&frame->References);
        }
        KeReleaseSpinLock(&FrameLock, irql);
        if (!frame) {
            return Finish(irp, STATUS_NO_DATA_DETECTED, 0);
        }
        ULONG bytes = FIELD_OFFSET(CAMERA_INPUT, Pixels) + frame->Length;
        if (!buffer || stack->Parameters.DeviceIoControl.OutputBufferLength < bytes) {
            ReleaseFrame(frame);
            return Finish(irp, STATUS_BUFFER_TOO_SMALL, 0);
        }
        CAMERA_INPUT *output = buffer;
        output->Width = frame->Width;
        output->Height = frame->Height;
        output->Format = frame->Format;
        RtlCopyMemory(output->Pixels, frame->Pixels, frame->Length);
        ReleaseFrame(frame);
        return Finish(irp, STATUS_SUCCESS, bytes);
    }
    case CAMERA_GET_FORMAT: {
        if (!buffer || stack->Parameters.DeviceIoControl.OutputBufferLength < sizeof(CAMERA_STATUS)) {
            return Finish(irp, STATUS_BUFFER_TOO_SMALL, 0);
        }
        KIRQL irql;
        KeAcquireSpinLock(&FrameLock, &irql);
        CAMERA_STATUS reply = CaptureStatus;
        if (OriginalFrame && KeQueryInterruptTime() - OriginalFrame->Published >= CAMERA_FRESHNESS) {
            reply.SourceSize = 0;
        }
        *(CAMERA_STATUS *)buffer = reply;
        KeReleaseSpinLock(&FrameLock, irql);
        return Finish(irp, STATUS_SUCCESS, sizeof(CAMERA_STATUS));
    }
    case CAMERA_PUBLISH: {
        if (!buffer || length < (ULONG)FIELD_OFFSET(CAMERA_INPUT, Pixels)) {
            return Finish(irp, STATUS_INVALID_PARAMETER, 0);
        }
        const CAMERA_INPUT *input = buffer;
        ULONG rawSize = Yuy2Bytes(input->Width, input->Height);
        ULONG pixels = length - FIELD_OFFSET(CAMERA_INPUT, Pixels);
        BOOLEAN valid = input->Format == CAMERA_YUY2 && pixels == rawSize;
        if (input->Format == CAMERA_MJPG && pixels >= 4 && pixels <= CAMERA_MAX_FRAME) {
            valid = input->Pixels[0] == 0xff && input->Pixels[1] == 0xd8 &&
                input->Pixels[pixels - 2] == 0xff && input->Pixels[pixels - 1] == 0xd9;
        }
        if (!rawSize || !valid) {
            return Finish(irp, STATUS_INVALID_PARAMETER, 0);
        }
        CAMERA_FRAME *frame = ExAllocatePool2(POOL_FLAG_NON_PAGED,
            FIELD_OFFSET(CAMERA_FRAME, Pixels) + pixels, CAMERA_TAG);
        if (!frame) {
            return Finish(irp, STATUS_INSUFFICIENT_RESOURCES, 0);
        }
        frame->References = 1;
        frame->Published = KeQueryInterruptTime();
        frame->Width = input->Width;
        frame->Height = input->Height;
        frame->Format = input->Format;
        frame->Length = pixels;
        RtlCopyMemory(frame->Pixels, input->Pixels, pixels);
        SetFrame(frame);
        return Finish(irp, STATUS_SUCCESS, 0);
    }
    default:
        return Finish(irp, STATUS_INVALID_DEVICE_REQUEST, 0);
    }
}

static VOID
RememberPin(CAMERA_DEVICE *device, PFILE_OBJECT file)
{
    /* The KS pin create name is followed by KSPIN_CONNECT and its format.
       Copy the packed values to aligned locals before interpreting them. */
    static const WCHAR name[] = KSSTRING_Pin L"\\";
    const ULONG prefix = sizeof(name) - sizeof(WCHAR);
    const ULONG offset = prefix + sizeof(KSPIN_CONNECT);
    if (!file || !file->RelatedFileObject || !file->FileName.Buffer ||
        file->FileName.Length < offset + sizeof(KSDATAFORMAT) ||
        RtlCompareMemory(file->FileName.Buffer, name, prefix) != prefix) {
        return;
    }
    const UCHAR *start = (const UCHAR *)file->FileName.Buffer + offset;
    KSDATAFORMAT format;
    RtlCopyMemory(&format, start, sizeof(format));
    if (format.FormatSize > file->FileName.Length - offset ||
        !IsEqualGUID(&format.MajorFormat, &VideoMajor) ||
        (!IsEqualGUID(&format.SubFormat, &Yuy2Subtype) &&
         !IsEqualGUID(&format.SubFormat, &MjpgSubtype))) {
        return;
    }

    ULONG bitmapOffset;
    if (IsEqualGUID(&format.Specifier, &VideoInfo)) {
        bitmapOffset = sizeof(format) + FIELD_OFFSET(KS_VIDEOINFOHEADER, bmiHeader);
    } else if (IsEqualGUID(&format.Specifier, &VideoInfo2)) {
        bitmapOffset = sizeof(format) + FIELD_OFFSET(KS_VIDEOINFOHEADER2, bmiHeader);
    } else {
        return;
    }

    KS_BITMAPINFOHEADER bitmap;
    if (format.FormatSize < bitmapOffset + sizeof(bitmap)) {
        return;
    }
    RtlCopyMemory(&bitmap, start + bitmapOffset, sizeof(bitmap));
    if (bitmap.biCompression != format.SubFormat.Data1 ||
        bitmap.biWidth <= 0 || bitmap.biHeight <= 0 ||
        !Yuy2Bytes((ULONG)bitmap.biWidth, (ULONG)bitmap.biHeight)) {
        return;
    }
    CAMERA_PIN *pin = ExAllocatePool2(POOL_FLAG_NON_PAGED, sizeof(*pin), CAMERA_TAG);
    if (!pin) {
        return;
    }
    pin->File = file;
    pin->Width = (ULONG)bitmap.biWidth;
    pin->Height = (ULONG)bitmap.biHeight;
    pin->Format = bitmap.biCompression;
    KIRQL irql;
    KeAcquireSpinLock(&FrameLock, &irql);
    InsertTailList(&device->Pins, &pin->Link);
    KeReleaseSpinLock(&FrameLock, irql);
}

static VOID
ForgetPin(CAMERA_DEVICE *device, PFILE_OBJECT file)
{
    KIRQL irql;
    CAMERA_PIN *pin = NULL;
    KeAcquireSpinLock(&FrameLock, &irql);
    for (PLIST_ENTRY entry = device->Pins.Flink; entry != &device->Pins; entry = entry->Flink) {
        CAMERA_PIN *candidate = CONTAINING_RECORD(entry, CAMERA_PIN, Link);
        if (candidate->File == file) {
            RemoveEntryList(entry);
            pin = candidate;
            break;
        }
    }
    KeReleaseSpinLock(&FrameLock, irql);
    if (pin) {
        ExFreePoolWithTag(pin, CAMERA_TAG);
    }
}

static CAMERA_FRAME *
GetFrame(CAMERA_DEVICE *device, PFILE_OBJECT file, CAMERA_STATUS *native,
    BOOLEAN *record, ULONG *epoch)
{
    KIRQL irql;
    CAMERA_FRAME *frame = NULL;
    KeAcquireSpinLock(&FrameLock, &irql);
    for (PLIST_ENTRY entry = device->Pins.Flink; entry != &device->Pins; entry = entry->Flink) {
        const CAMERA_PIN *pin = CONTAINING_RECORD(entry, CAMERA_PIN, Link);
        if (pin->File == file) {
            CaptureStatus.Width = pin->Width;
            CaptureStatus.Height = pin->Height;
            CaptureStatus.Format = pin->Format;
            *native = CaptureStatus;
            *record = RecordSource;
            *epoch = SourceEpoch;
            if (PublishedFrame && PublishedFrame->Width == pin->Width &&
                PublishedFrame->Height == pin->Height && PublishedFrame->Format == pin->Format &&
                KeQueryInterruptTime() - PublishedFrame->Published < CAMERA_FRESHNESS) {
                frame = PublishedFrame;
                InterlockedIncrement(&frame->References);
            }
            break;
        }
    }
    KeReleaseSpinLock(&FrameLock, irql);
    return frame;
}

static VOID
SaveSource(const CAMERA_STATUS *native, const UCHAR *data, ULONG bytes, ULONG epoch)
{
    CAMERA_FRAME *frame = ExAllocatePool2(POOL_FLAG_NON_PAGED,
        FIELD_OFFSET(CAMERA_FRAME, Pixels) + bytes, CAMERA_TAG);
    if (!frame) {
        return;
    }

    frame->References = 1;
    frame->Published = KeQueryInterruptTime();
    frame->Width = native->Width;
    frame->Height = native->Height;
    frame->Format = native->Format;
    frame->Length = bytes;
    RtlCopyMemory(frame->Pixels, data, bytes);

    KIRQL irql;
    KeAcquireSpinLock(&FrameLock, &irql);
    if (!RecordSource || SourceEpoch != epoch) {
        KeReleaseSpinLock(&FrameLock, irql);
        ReleaseFrame(frame);
        return;
    }
    CAMERA_FRAME *old = OriginalFrame;
    OriginalFrame = frame;
    CaptureStatus.SourceSize = FIELD_OFFSET(CAMERA_INPUT, Pixels) + bytes;
    CaptureStatus.SourceSequence++;
    KeReleaseSpinLock(&FrameLock, irql);
    ReleaseFrame(old);
}

static VOID
ReplaceSample(CAMERA_DEVICE *device, PIRP irp, PIO_STACK_LOCATION stack)
{
    /* Work only with the I/O-manager-owned buffered header and a single
       locked MDL produced by the lower streaming driver. */
    PMDL mdl = irp->MdlAddress;
    ULONG_PTR headerBytes = irp->IoStatus.Information;
    if (KeGetCurrentIrql() > DISPATCH_LEVEL ||
        !(irp->Flags & IRP_BUFFERED_IO) || !irp->AssociatedIrp.SystemBuffer ||
        headerBytes < sizeof(KSSTREAM_HEADER) ||
        headerBytes > stack->Parameters.DeviceIoControl.OutputBufferLength ||
        !mdl || mdl->Next || !(mdl->MdlFlags & MDL_PAGES_LOCKED)) {
        return;
    }

    KSSTREAM_HEADER *header = irp->AssociatedIrp.SystemBuffer;
    const ULONG unsupported = KSSTREAM_HEADER_OPTIONSF_TYPECHANGED |
        KSSTREAM_HEADER_OPTIONSF_BUFFEREDTRANSFER | KSSTREAM_HEADER_OPTIONSF_VRAM_DATA_TRANSFER |
        KSSTREAM_HEADER_OPTIONSF_SECUREBUFFERTRANSFER | KSSTREAM_HEADER_OPTIONSF_LOOPEDDATA;
    if (header->Size != headerBytes || (header->OptionsFlags & unsupported) ||
        (header->Data != MmGetMdlVirtualAddress(mdl)) ||
        header->DataUsed > header->FrameExtent || header->FrameExtent > MmGetMdlByteCount(mdl)) {
        return;
    }

    CAMERA_STATUS native = {0};
    BOOLEAN record = FALSE;
    ULONG epoch = 0;
    CAMERA_FRAME *frame = GetFrame(device, stack->FileObject, &native, &record, &epoch);
    if ((!frame && !record) || header->DataUsed > CAMERA_MAX_FRAME || header->DataUsed < 4) {
        ReleaseFrame(frame);
        return;
    }

    PUCHAR destination = MmGetSystemAddressForMdlSafe(mdl, NormalPagePriority | MdlMappingNoExecute);
    if (!destination ||
        (native.Format == CAMERA_YUY2 && header->DataUsed != Yuy2Bytes(native.Width, native.Height)) ||
        (native.Format == CAMERA_MJPG && (destination[0] != 0xff || destination[1] != 0xd8))) {
        ReleaseFrame(frame);
        return;
    }
    if (record) {
        SaveSource(&native, destination, header->DataUsed, epoch);
    }
    if (frame && frame->Length <= header->FrameExtent) {
        RtlCopyMemory(destination, frame->Pixels, frame->Length);
        if (frame->Length < header->DataUsed) {
            RtlZeroMemory(destination + frame->Length, header->DataUsed - frame->Length);
        }
        header->DataUsed = frame->Length;
        KIRQL irql;
        KeAcquireSpinLock(&FrameLock, &irql);
        CaptureStatus.Replaced++;
        KeReleaseSpinLock(&FrameLock, irql);
    }
    ReleaseFrame(frame);
}

_Use_decl_annotations_
NTSTATUS CameraComplete(PDEVICE_OBJECT object, PIRP irp, PVOID context)
{
    UNREFERENCED_PARAMETER(object);
    CAMERA_DEVICE *device = context;
    PIO_STACK_LOCATION stack = IoGetCurrentIrpStackLocation(irp);
    if (NT_SUCCESS(irp->IoStatus.Status) && stack->MajorFunction == IRP_MJ_DEVICE_CONTROL &&
        stack->Parameters.DeviceIoControl.IoControlCode == IOCTL_KS_READ_STREAM) {
        ReplaceSample(device, irp, stack);
    } else if (!NT_SUCCESS(irp->IoStatus.Status) && stack->MajorFunction == IRP_MJ_CREATE) {
        ForgetPin(device, stack->FileObject);
    }
    if (irp->PendingReturned) {
        IoMarkIrpPending(irp);
    }
    IoReleaseRemoveLock(&device->RemoveLock, irp);
    return STATUS_CONTINUE_COMPLETION;
}

_Use_decl_annotations_
NTSTATUS CameraDispatch(PDEVICE_OBJECT object, PIRP irp)
{
    PIO_STACK_LOCATION stack = IoGetCurrentIrpStackLocation(irp);
    if (object == ControlDevice) {
        return ControlDispatch(irp, stack);
    }

    CAMERA_DEVICE *device = object->DeviceExtension;
    NTSTATUS status = IoAcquireRemoveLock(&device->RemoveLock, irp);
    if (!NT_SUCCESS(status)) {
        return Finish(irp, status, 0);
    }
    if (stack->MajorFunction == IRP_MJ_CREATE) {
        RememberPin(device, stack->FileObject);
    } else if (stack->MajorFunction == IRP_MJ_CLOSE) {
        ForgetPin(device, stack->FileObject);
    } else if (stack->MajorFunction == IRP_MJ_PNP && stack->MinorFunction == IRP_MN_REMOVE_DEVICE) {
        PDEVICE_OBJECT lower = device->Lower;
        IoSkipCurrentIrpStackLocation(irp);
        status = IoCallDriver(lower, irp);
        IoReleaseRemoveLockAndWait(&device->RemoveLock, irp);
        while (!IsListEmpty(&device->Pins)) {
            PLIST_ENTRY entry = RemoveHeadList(&device->Pins);
            ExFreePoolWithTag(CONTAINING_RECORD(entry, CAMERA_PIN, Link), CAMERA_TAG);
        }
        IoDetachDevice(lower);
        IoDeleteDevice(object);
        return status;
    }

    IoCopyCurrentIrpStackLocationToNext(irp);
    IoSetCompletionRoutine(irp, CameraComplete, device, TRUE, TRUE, TRUE);
    return IoCallDriver(device->Lower, irp);
}

_Use_decl_annotations_
NTSTATUS CameraAdd(PDRIVER_OBJECT driver, PDEVICE_OBJECT pdo)
{
    PDEVICE_OBJECT object;
    NTSTATUS status = IoCreateDevice(driver, sizeof(CAMERA_DEVICE), NULL,
        FILE_DEVICE_UNKNOWN, 0, FALSE, &object);
    if (!NT_SUCCESS(status)) {
        return status;
    }
    CAMERA_DEVICE *device = object->DeviceExtension;
    InitializeListHead(&device->Pins);
    IoInitializeRemoveLock(&device->RemoveLock, CAMERA_TAG, 0, 0);
    status = IoAttachDeviceToDeviceStackSafe(object, pdo, &device->Lower);
    if (!NT_SUCCESS(status)) {
        IoDeleteDevice(object);
        return status;
    }
    PDEVICE_OBJECT lower = device->Lower;
    object->DeviceType = lower->DeviceType;
    object->Characteristics = lower->Characteristics;
    object->Flags |= lower->Flags & (DO_BUFFERED_IO | DO_DIRECT_IO | DO_POWER_PAGABLE | DO_POWER_INRUSH);
    object->Flags &= ~DO_DEVICE_INITIALIZING;
    return STATUS_SUCCESS;
}

_Use_decl_annotations_
VOID CameraUnload(PDRIVER_OBJECT driver)
{
    UNREFERENCED_PARAMETER(driver);
    IoDeleteSymbolicLink(&ControlLink);
    IoDeleteDevice(ControlDevice);
    SetFrame(NULL);
    SetSourceMode(FALSE);
}

_Use_decl_annotations_
NTSTATUS DriverEntry(PDRIVER_OBJECT driver, PUNICODE_STRING registryPath)
{
    UNREFERENCED_PARAMETER(registryPath);
    KeInitializeSpinLock(&FrameLock);
    UNICODE_STRING name = RTL_CONSTANT_STRING(L"\\Device\\VideoSwitcherCameraFrames");
    UNICODE_STRING access = RTL_CONSTANT_STRING(L"D:P(A;;GA;;;SY)(A;;GA;;;BA)");
    NTSTATUS status = IoCreateDeviceSecure(driver, 0, &name, FILE_DEVICE_UNKNOWN,
        FILE_DEVICE_SECURE_OPEN, TRUE, &access, &ControlClass, &ControlDevice);
    if (!NT_SUCCESS(status)) {
        return status;
    }
    status = IoCreateSymbolicLink(&ControlLink, &name);
    if (!NT_SUCCESS(status)) {
        IoDeleteDevice(ControlDevice);
        return status;
    }

    driver->DriverExtension->AddDevice = CameraAdd;
    driver->DriverUnload = CameraUnload;
    for (ULONG major = 0; major <= IRP_MJ_MAXIMUM_FUNCTION; ++major) {
        driver->MajorFunction[major] = CameraDispatch;
    }
    ControlDevice->Flags &= ~DO_DEVICE_INITIALIZING;
    return STATUS_SUCCESS;
}
