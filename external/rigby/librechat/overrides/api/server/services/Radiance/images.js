let imageQueue = Promise.resolve();

function queueRadianceImage(generate) {
  const next = imageQueue.then(generate);
  imageQueue = next.then(
    () => undefined,
    () => undefined,
  );
  return next;
}

module.exports = { queueRadianceImage };
