import { useEffect, useState } from 'react';
import { Video } from 'lucide-react';
import api from '@/api/client';
import { cn } from '@/lib/utils';

interface CameraStreamProps {
  cameraId: number;
  name: string;
  online: boolean;
  className?: string;
}

/** How long to wait for the very first frame, and between later attempts. */
const FIRST_FRAME_MS = 1500;
const RETRY_MS = 3000;
const MAX_ATTEMPTS = 20;

/**
 * Live MJPEG tile for one camera.
 *
 * An `<img>` whose stream failed to open - the camera was still starting, the
 * token had not been written to localStorage yet, the API was warming up -
 * never retries on its own, so the tile stayed black until the page was
 * reloaded. This component reopens the stream (with a cache-busting query)
 * until the first frame is decoded and starts over when the camera comes back
 * online.
 */
export function CameraStream({ cameraId, name, online, className }: CameraStreamProps) {
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState(false);

  // A camera that comes back online (or another camera in this slot) starts fresh.
  useEffect(() => {
    setLoaded(false);
    setAttempt(0);
  }, [cameraId, online]);

  // Keep retrying until the first frame arrives, then stop hammering the API.
  useEffect(() => {
    if (!online || loaded || attempt >= MAX_ATTEMPTS) return;
    const delay = attempt === 0 ? FIRST_FRAME_MS : RETRY_MS;
    const timer = window.setTimeout(() => setAttempt((n) => n + 1), delay);
    return () => window.clearTimeout(timer);
  }, [online, loaded, attempt]);

  if (!online) {
    return (
      <div className={cn('flex size-full items-center justify-center text-muted-foreground/60', className)}>
        <Video className="size-8" strokeWidth={1.5} />
      </div>
    );
  }

  const base = api.getCameraStreamUrl(cameraId);
  const src = attempt === 0 ? base : `${base}${base.includes('?') ? '&' : '?'}_r=${attempt}`;

  return (
    <img
      key={attempt}
      src={src}
      alt={`تصویر زنده ${name}`}
      className={cn('size-full object-cover', className)}
      draggable={false}
      onLoad={() => setLoaded(true)}
    />
  );
}
