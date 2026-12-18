import { AddEquation, CustomBlending, OneFactor, SrcAlphaFactor } from "three";
import { describe, expect, it } from "vitest";
import { ADD } from "./orbRenderer";
import { CORE_FRAGMENT } from "./shaders";

describe("blend aditivo do orbe WebGL", () => {
  it("acumula alpha junto com a cor (premultiplicado válido no compositor de GPU)", () => {
    expect(ADD.blending).toBe(CustomBlending);
    expect(ADD.blendEquation).toBe(AddEquation);
    expect(ADD.blendSrc).toBe(SrcAlphaFactor);
    expect(ADD.blendDst).toBe(OneFactor);
    // Alpha nunca pode ficar travado em 0 (src*0 + dst*1) com clear alpha 0.
    expect(ADD.blendSrcAlpha).toBe(OneFactor);
    expect(ADD.blendDstAlpha).toBe(OneFactor);
    expect(ADD.depthWrite).toBe(false);
  });

  it("núcleo escreve alpha = maior canal (cor <= alpha, sem disco opaco)", () => {
    expect(CORE_FRAGMENT).toContain("max(max(col.r, col.g)");
    expect(CORE_FRAGMENT).toContain("vec4(col / m, min(m, 1.0))");
    expect(CORE_FRAGMENT).not.toContain("vec4(col, 1.0)");
  });
});
