package ru.talant.gameslan

import android.graphics.Bitmap
import android.graphics.Color
import kotlin.math.abs

data class QrCode(
    val version: Int,
    val size: Int,
    val modules: BooleanArray,
) {
    fun isDark(x: Int, y: Int): Boolean = modules[y * size + x]
}

/**
 * Compact QR Code generator: byte mode, ECC level M, versions 1..10.
 * Implements Reed-Solomon ECC, interleaving, masks, penalty scoring and
 * quiet-zone rendering without any third-party dependencies.
 */
object QrCodeGenerator {
    private const val MIN_VERSION = 1
    private const val MAX_VERSION = 10
    private const val QUIET_ZONE = 4

    // ECC level M tables for versions 1..10 (index 0 is unused).
    private val ECC_PER_BLOCK_M = intArrayOf(
        0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26,
    )
    private val NUM_BLOCKS_M = intArrayOf(
        0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5,
    )
    private const val ECC_FORMAT_BITS_M = 0 // L=1, M=0, Q=3, H=2

    private const val PENALTY_N1 = 3
    private const val PENALTY_N2 = 3
    private const val PENALTY_N3 = 40
    private const val PENALTY_N4 = 10

    private class BitBuffer {
        val bits = ArrayList<Boolean>()

        fun appendBits(value: Int, length: Int) {
            for (i in length - 1 downTo 0) {
                bits.add(((value ushr i) and 1) != 0)
            }
        }
    }

    fun encodeText(text: String, versionOverride: Int? = null): QrCode {
        val dataBytes = text.toByteArray(Charsets.UTF_8)
        val version = versionOverride
            ?: (MIN_VERSION..MAX_VERSION).firstOrNull { candidate ->
                val countBits = if (candidate <= 9) 8 else 16
                4 + countBits + dataBytes.size * 8 <= dataCapacityBytes(candidate) * 8
            }
            ?: throw IllegalArgumentException(
                "Текст слишком длинный для QR-кода (версии 1–10, ECC M)",
            )
        require(version in MIN_VERSION..MAX_VERSION) {
            "Неподдерживаемая версия QR: $version"
        }
        val countBits = if (version <= 9) 8 else 16
        val capacityBytes = dataCapacityBytes(version)
        require(dataBytes.size < (1 shl countBits)) {
            "Слишком много байт для QR версии $version"
        }
        val capacityBits = capacityBytes * 8
        val bitBuffer = BitBuffer()
        bitBuffer.appendBits(0b0100, 4) // Byte mode
        bitBuffer.appendBits(dataBytes.size, countBits)
        for (value in dataBytes) {
            bitBuffer.appendBits(value.toInt() and 0xFF, 8)
        }
        val terminator = minOf(4, capacityBits - bitBuffer.bits.size)
        bitBuffer.appendBits(0, terminator)
        while (bitBuffer.bits.size % 8 != 0) {
            bitBuffer.appendBits(0, 1)
        }
        val data = ByteArray(capacityBytes)
        var dataIndex = 0
        var currentByte = 0
        var bitCount = 0
        for (bit in bitBuffer.bits) {
            currentByte = (currentByte shl 1) or (if (bit) 1 else 0)
            bitCount++
            if (bitCount == 8) {
                data[dataIndex++] = currentByte.toByte()
                currentByte = 0
                bitCount = 0
            }
        }
        var useSecondPad = false
        while (dataIndex < data.size) {
            data[dataIndex++] = (if (useSecondPad) 0x11 else 0xEC).toByte()
            useSecondPad = !useSecondPad
        }
        val codewords = addEccAndInterleave(data, version)
        return QrCode(version, version * 4 + 17, drawQr(version, codewords))
    }

    fun renderBitmap(
        text: String,
        targetSizePx: Int,
        darkColor: Int = Color.BLACK,
        lightColor: Int = Color.WHITE,
    ): Bitmap {
        val qr = encodeText(text)
        val totalModules = qr.size + QUIET_ZONE * 2
        val scale = maxOf(1, targetSizePx / totalModules)
        val dimension = totalModules * scale
        val pixels = IntArray(dimension * dimension)
        for (y in 0 until dimension) {
            val moduleY = y / scale - QUIET_ZONE
            for (x in 0 until dimension) {
                val moduleX = x / scale - QUIET_ZONE
                val dark = moduleX in 0 until qr.size &&
                    moduleY in 0 until qr.size &&
                    qr.isDark(moduleX, moduleY)
                pixels[y * dimension + x] = if (dark) darkColor else lightColor
            }
        }
        return Bitmap.createBitmap(
            pixels,
            dimension,
            dimension,
            Bitmap.Config.ARGB_8888,
        )
    }

    private fun dataCapacityBytes(version: Int): Int {
        val rawCodewords = numRawDataModules(version) / 8
        return rawCodewords - ECC_PER_BLOCK_M[version] * NUM_BLOCKS_M[version]
    }

    private fun numRawDataModules(version: Int): Int {
        var result = (16 * version + 128) * version + 64
        if (version >= 2) {
            val numAlign = version / 7 + 2
            result -= (25 * numAlign - 10) * numAlign - 55
            if (version >= 7) {
                result -= 36
            }
        }
        return result
    }

    private fun alignmentPatternPositions(version: Int): IntArray {
        if (version == 1) return IntArray(0)
        val numAlign = version / 7 + 2
        val step = if (version == 32) {
            26
        } else {
            (version * 4 + numAlign * 2 + 1) / (numAlign * 2 - 2) * 2
        }
        val result = IntArray(numAlign)
        result[0] = 6
        var pos = version * 4 + 10
        for (index in result.size - 1 downTo 1) {
            result[index] = pos
            pos -= step
        }
        return result
    }

    private fun addEccAndInterleave(data: ByteArray, version: Int): ByteArray {
        val numBlocks = NUM_BLOCKS_M[version]
        val blockEccLen = ECC_PER_BLOCK_M[version]
        val rawCodewords = numRawDataModules(version) / 8
        val numShortBlocks = numBlocks - rawCodewords % numBlocks
        val shortBlockLen = rawCodewords / numBlocks
        val rsDivisor = reedSolomonComputeDivisor(blockEccLen)
        val dataBlocks = ArrayList<ByteArray>(numBlocks)
        val eccBlocks = ArrayList<ByteArray>(numBlocks)
        var offset = 0
        for (blockIndex in 0 until numBlocks) {
            val dataLen = shortBlockLen - blockEccLen +
                (if (blockIndex < numShortBlocks) 0 else 1)
            val blockData = data.copyOfRange(offset, offset + dataLen)
            offset += dataLen
            dataBlocks.add(blockData)
            eccBlocks.add(reedSolomonComputeRemainder(blockData, rsDivisor))
        }
        val result = ByteArray(rawCodewords)
        var out = 0
        val maxDataLen = shortBlockLen - blockEccLen +
            (if (numShortBlocks < numBlocks) 1 else 0)
        for (column in 0 until maxDataLen) {
            for (blockIndex in 0 until numBlocks) {
                val block = dataBlocks[blockIndex]
                if (column < block.size) {
                    result[out++] = block[column]
                }
            }
        }
        for (column in 0 until blockEccLen) {
            for (blockIndex in 0 until numBlocks) {
                result[out++] = eccBlocks[blockIndex][column]
            }
        }
        check(out == rawCodewords) {
            "Некорректная длина QR-потока: $out != $rawCodewords"
        }
        return result
    }

    private fun reedSolomonComputeDivisor(degree: Int): ByteArray {
        require(degree in 1..255)
        val result = ByteArray(degree)
        result[degree - 1] = 1
        var root = 1
        for (i in 0 until degree) {
            for (j in 0 until degree) {
                result[j] = reedSolomonMultiply(
                    result[j].toInt() and 0xFF,
                    root,
                ).toByte()
                if (j + 1 < degree) {
                    result[j] = (result[j].toInt() xor result[j + 1].toInt()).toByte()
                }
            }
            root = reedSolomonMultiply(root, 0x02)
        }
        return result
    }

    private fun reedSolomonComputeRemainder(
        data: ByteArray,
        divisor: ByteArray,
    ): ByteArray {
        val result = ByteArray(divisor.size)
        for (b in data) {
            val factor = (b.toInt() xor result[0].toInt()) and 0xFF
            for (i in 0 until result.size - 1) {
                result[i] = result[i + 1]
            }
            result[result.size - 1] = 0
            for (i in divisor.indices) {
                val product = reedSolomonMultiply(
                    divisor[i].toInt() and 0xFF,
                    factor,
                )
                result[i] = (result[i].toInt() xor product).toByte()
            }
        }
        return result
    }

    private fun reedSolomonMultiply(x: Int, y: Int): Int {
        var z = 0
        for (i in 7 downTo 0) {
            z = (z shl 1) xor ((z ushr 7) * 0x11D)
            z = z xor (((y ushr i) and 1) * x)
        }
        return z
    }

    private fun drawQr(version: Int, codewords: ByteArray): BooleanArray {
        val size = version * 4 + 17
        val modules = BooleanArray(size * size)
        val isFunction = BooleanArray(size * size)

        fun getBit(value: Int, index: Int): Boolean =
            ((value ushr index) and 1) != 0

        fun setFunctionModule(x: Int, y: Int, dark: Boolean) {
            if (x in 0 until size && y in 0 until size) {
                val index = y * size + x
                modules[index] = dark
                isFunction[index] = true
            }
        }

        fun drawFinderPattern(cx: Int, cy: Int) {
            for (dy in -4..4) {
                for (dx in -4..4) {
                    val x = cx + dx
                    val y = cy + dy
                    if (x in 0 until size && y in 0 until size) {
                        val distance = maxOf(abs(dx), abs(dy))
                        setFunctionModule(x, y, distance != 2 && distance != 4)
                    }
                }
            }
        }

        fun drawFormatBits(mask: Int) {
            val data = (ECC_FORMAT_BITS_M shl 3) or mask
            var rem = data
            for (i in 0 until 10) {
                rem = (rem shl 1) xor ((rem ushr 9) * 0x537)
            }
            val bits = ((data shl 10) or rem) xor 0x5412
            for (i in 0..5) {
                setFunctionModule(8, i, getBit(bits, i))
            }
            setFunctionModule(8, 7, getBit(bits, 6))
            setFunctionModule(8, 8, getBit(bits, 7))
            setFunctionModule(7, 8, getBit(bits, 8))
            for (i in 9 until 15) {
                setFunctionModule(14 - i, 8, getBit(bits, i))
            }
            for (i in 0 until 8) {
                setFunctionModule(size - 1 - i, 8, getBit(bits, i))
            }
            for (i in 8 until 15) {
                setFunctionModule(8, size - 15 + i, getBit(bits, i))
            }
            setFunctionModule(8, size - 8, true)
        }

        fun drawFunctionPatterns() {
            for (i in 0 until size) {
                setFunctionModule(6, i, i % 2 == 0)
                setFunctionModule(i, 6, i % 2 == 0)
            }
            drawFinderPattern(3, 3)
            drawFinderPattern(size - 4, 3)
            drawFinderPattern(3, size - 4)
            val alignPositions = alignmentPatternPositions(version)
            for (i in alignPositions.indices) {
                for (j in alignPositions.indices) {
                    val cx = alignPositions[i]
                    val cy = alignPositions[j]
                    if (
                        (cx == 6 && cy == 6) ||
                        (cx == 6 && cy == size - 7) ||
                        (cx == size - 7 && cy == 6)
                    ) {
                        continue
                    }
                    for (dy in -2..2) {
                        for (dx in -2..2) {
                            setFunctionModule(
                                cx + dx,
                                cy + dy,
                                maxOf(abs(dx), abs(dy)) != 1,
                            )
                        }
                    }
                }
            }
            if (version >= 7) {
                var rem = version
                for (i in 0 until 12) {
                    rem = (rem shl 1) xor ((rem ushr 11) * 0x1F25)
                }
                val bits = (version shl 12) or rem
                for (i in 0 until 18) {
                    val dark = getBit(bits, i)
                    val a = size - 11 + i % 3
                    val b = i / 3
                    setFunctionModule(a, b, dark)
                    setFunctionModule(b, a, dark)
                }
            }
            drawFormatBits(0)
        }

        fun drawCodewords(data: ByteArray) {
            var bitIndex = 0
            var right = size - 1
            while (right >= 1) {
                if (right == 6) {
                    right = 5
                }
                for (vert in 0 until size) {
                    for (j in 0 until 2) {
                        val x = right - j
                        val upward = ((right + 1) and 2) == 0
                        val y = if (upward) size - 1 - vert else vert
                        val index = y * size + x
                        if (!isFunction[index] && bitIndex < data.size * 8) {
                            modules[index] = getBit(
                                data[bitIndex ushr 3].toInt() and 0xFF,
                                7 - (bitIndex and 7),
                            )
                            bitIndex++
                        }
                    }
                }
                right -= 2
            }
        }

        fun maskBit(mask: Int, x: Int, y: Int): Boolean = when (mask) {
            0 -> (x + y) % 2 == 0
            1 -> y % 2 == 0
            2 -> x % 3 == 0
            3 -> (x + y) % 3 == 0
            4 -> (x / 3 + y / 2) % 2 == 0
            5 -> (x * y) % 2 + (x * y) % 3 == 0
            6 -> ((x * y) % 2 + (x * y) % 3) % 2 == 0
            7 -> ((x + y) % 2 + (x * y) % 3) % 2 == 0
            else -> false
        }

        fun applyMask(mask: Int) {
            for (y in 0 until size) {
                for (x in 0 until size) {
                    val index = y * size + x
                    if (!isFunction[index] && maskBit(mask, x, y)) {
                        modules[index] = !modules[index]
                    }
                }
            }
        }

        fun finderPenaltyAddHistory(
            currentRunLengthIn: Int,
            runHistory: IntArray,
        ) {
            var len = currentRunLengthIn
            if (runHistory[0] == 0) {
                len += size
            }
            for (i in runHistory.size - 1 downTo 1) {
                runHistory[i] = runHistory[i - 1]
            }
            runHistory[0] = len
        }

        fun finderPenaltyCountPatterns(runHistory: IntArray): Int {
            val n = runHistory[1]
            val core = n > 0 &&
                runHistory[2] == n &&
                runHistory[3] == n * 3 &&
                runHistory[4] == n &&
                runHistory[5] == n
            var count = 0
            if (core && runHistory[0] >= n * 4 && runHistory[6] >= n) count++
            if (core && runHistory[6] >= n * 4 && runHistory[0] >= n) count++
            return count
        }

        fun finderPenaltyTerminateAndCount(
            currentRunColor: Boolean,
            currentRunLengthIn: Int,
            runHistory: IntArray,
        ): Int {
            var len = currentRunLengthIn
            if (currentRunColor) {
                finderPenaltyAddHistory(len, runHistory)
                len = 0
            }
            len += size
            finderPenaltyAddHistory(len, runHistory)
            return finderPenaltyCountPatterns(runHistory)
        }

        fun penaltyScore(): Int {
            var result = 0
            for (y in 0 until size) {
                var runColor = false
                var runLength = 0
                val runHistory = IntArray(7)
                for (x in 0 until size) {
                    val dark = modules[y * size + x]
                    if (dark == runColor) {
                        runLength++
                        if (runLength == 5) {
                            result += PENALTY_N1
                        } else if (runLength > 5) {
                            result++
                        }
                    } else {
                        finderPenaltyAddHistory(runLength, runHistory)
                        if (!runColor) {
                            result += finderPenaltyCountPatterns(runHistory) *
                                PENALTY_N3
                        }
                        runColor = dark
                        runLength = 1
                    }
                }
                result += finderPenaltyTerminateAndCount(
                    runColor,
                    runLength,
                    runHistory,
                ) * PENALTY_N3
            }
            for (x in 0 until size) {
                var runColor = false
                var runLength = 0
                val runHistory = IntArray(7)
                for (y in 0 until size) {
                    val dark = modules[y * size + x]
                    if (dark == runColor) {
                        runLength++
                        if (runLength == 5) {
                            result += PENALTY_N1
                        } else if (runLength > 5) {
                            result++
                        }
                    } else {
                        finderPenaltyAddHistory(runLength, runHistory)
                        if (!runColor) {
                            result += finderPenaltyCountPatterns(runHistory) *
                                PENALTY_N3
                        }
                        runColor = dark
                        runLength = 1
                    }
                }
                result += finderPenaltyTerminateAndCount(
                    runColor,
                    runLength,
                    runHistory,
                ) * PENALTY_N3
            }
            for (y in 0 until size - 1) {
                for (x in 0 until size - 1) {
                    val color = modules[y * size + x]
                    if (
                        color == modules[y * size + x + 1] &&
                        color == modules[(y + 1) * size + x] &&
                        color == modules[(y + 1) * size + x + 1]
                    ) {
                        result += PENALTY_N2
                    }
                }
            }
            var dark = 0
            for (module in modules) {
                if (module) dark++
            }
            val total = size * size
            val k = (abs(dark * 20 - total * 10) + total - 1) / total - 1
            result += k * PENALTY_N4
            return result
        }

        drawFunctionPatterns()
        drawCodewords(codewords)
        var minPenalty = Int.MAX_VALUE
        var bestMask = 0
        for (mask in 0 until 8) {
            applyMask(mask)
            drawFormatBits(mask)
            val penalty = penaltyScore()
            if (penalty < minPenalty) {
                minPenalty = penalty
                bestMask = mask
            }
            applyMask(mask)
        }
        applyMask(bestMask)
        drawFormatBits(bestMask)
        return modules
    }
}
