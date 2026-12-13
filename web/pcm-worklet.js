class PcmRecorder extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0]?.[0]
    if (channel?.length) {
      const pcm = Int16Array.from(channel, x => Math.round(Math.max(-1, Math.min(1, x)) * 32767))
      this.port.postMessage(pcm, [pcm.buffer])
    }
    return true
  }
}
registerProcessor('pcm-recorder', PcmRecorder)
